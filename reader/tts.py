"""SAPI5 speech with rate control, pause/resume and sentence-level navigation.

Sentences are queued onto SAPI's own async queue, so playback is gapless while
each sentence stays individually addressable for progress display and skipping.
"""

import math
import winreg

import comtypes.client

# SpeechVoiceSpeakFlags
SVSF_ASYNC = 1
SVSF_PURGE = 2

# SpeechRunState
SRSE_DONE = 1
SRSE_IS_SPEAKING = 2

_ONECORE_KEY = r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"
_ONECORE_ROOT = r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"

# How many sentences to keep on SAPI's queue ahead of the one playing. Bounded so
# a whole-chapter read does not enqueue thousands of streams up front.
_QUEUE_WINDOW = 60

MIN_RATE, MAX_RATE = -10, 10


def rate_to_speed(rate):
    """SAPI rate (-10..10) as a human-facing speed multiplier."""
    return 3.0 ** (rate / 10.0)


def speed_to_rate(speed):
    """Nearest SAPI rate for a desired speed multiplier."""
    rate = round(10.0 * math.log(max(speed, 0.05)) / math.log(3.0))
    return max(MIN_RATE, min(MAX_RATE, int(rate)))


def _onecore_voices():
    """OneCore voices, which SAPI's own enumeration hides but can still load."""
    found = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _ONECORE_KEY) as key:
            for i in range(winreg.QueryInfoKey(key)[0]):
                name = winreg.EnumKey(key, i)
                try:
                    with winreg.OpenKey(key, name) as sub:
                        desc = winreg.QueryValueEx(sub, "")[0]
                except OSError:
                    desc = name
                found.append((_ONECORE_ROOT + "\\" + name, str(desc)))
    except OSError:
        pass
    return found


class Speaker:
    """Wraps SAPI.SpVoice. All calls must come from the thread that built it."""

    def __init__(self):
        self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
        self._sentences = []
        self._stream_index = {}
        self._next_to_queue = 0
        self._current = 0
        self._paused = False
        self._finished = True

    # -- voices ---------------------------------------------------------------

    def voices(self):
        """[(id, description)] for every usable voice, OneCore included."""
        out = []
        seen = set()
        try:
            for token in self._voice.GetVoices():
                try:
                    vid, desc = token.Id, token.GetDescription()
                except Exception:
                    continue
                if vid not in seen:
                    seen.add(vid)
                    out.append((vid, desc))
        except Exception:
            pass
        for vid, desc in _onecore_voices():
            if vid not in seen and desc not in {d for _, d in out}:
                seen.add(vid)
                out.append((vid, desc))
        return out

    def current_voice_id(self):
        try:
            return self._voice.Voice.Id
        except Exception:
            return None

    def set_voice(self, voice_id):
        """Switch voice, restarting the current sentence if we were mid-read."""
        if not voice_id:
            return False
        resume_at = None if self._finished else self._current
        self.stop()
        try:
            token = comtypes.client.CreateObject("SAPI.SpObjectToken")
            token.SetId(voice_id)
            self._voice.Voice = token
        except Exception:
            return False
        if resume_at is not None:
            self._speak_from(resume_at)
        return True

    # -- output settings ------------------------------------------------------

    @property
    def rate(self):
        return int(self._voice.Rate)

    @rate.setter
    def rate(self, value):
        # Applies mid-sentence, so speed changes are heard immediately.
        self._voice.Rate = max(MIN_RATE, min(MAX_RATE, int(value)))

    @property
    def volume(self):
        return int(self._voice.Volume)

    @volume.setter
    def volume(self, value):
        self._voice.Volume = max(0, min(100, int(value)))

    # -- playback -------------------------------------------------------------

    def speak(self, sentences):
        """Begin reading a fresh list of sentences."""
        self.stop()
        self._sentences = list(sentences)
        if not self._sentences:
            return False
        self._speak_from(0)
        return True

    def _speak_from(self, index):
        index = max(0, min(index, len(self._sentences) - 1)) if self._sentences else 0
        self._purge()
        self._stream_index.clear()
        self._next_to_queue = index
        self._current = index
        self._finished = False
        self._paused = False
        self._pump()

    def _pump(self):
        """Top the SAPI queue back up to the look-ahead window."""
        while (
            self._next_to_queue < len(self._sentences)
            and self._next_to_queue - self._current < _QUEUE_WINDOW
        ):
            text = self._sentences[self._next_to_queue]
            try:
                stream = self._voice.Speak(text, SVSF_ASYNC)
            except Exception:
                self._finished = True
                return
            self._stream_index[int(stream)] = self._next_to_queue
            self._next_to_queue += 1

    def _purge(self):
        if self._paused:
            # A purge issued while paused leaves the engine wedged.
            try:
                self._voice.Resume()
            except Exception:
                pass
            self._paused = False
        try:
            self._voice.Speak("", SVSF_ASYNC | SVSF_PURGE)
        except Exception:
            pass

    def stop(self):
        self._purge()
        self._stream_index.clear()
        self._next_to_queue = len(self._sentences)
        self._finished = True
        self._paused = False

    def pause(self):
        if not self._finished and not self._paused:
            try:
                self._voice.Pause()
                self._paused = True
            except Exception:
                pass

    def resume(self):
        if self._paused:
            try:
                self._voice.Resume()
            except Exception:
                pass
            self._paused = False

    def toggle_pause(self):
        if self._paused:
            self.resume()
        elif not self._finished:
            self.pause()
        return self._paused

    def jump_to(self, index):
        if self._sentences and 0 <= index < len(self._sentences):
            self._speak_from(index)
            return True
        return False

    def skip(self, delta):
        if not self._sentences:
            return False
        return self.jump_to(self._current + delta)

    def restart(self):
        return self.jump_to(0)

    # -- status ---------------------------------------------------------------

    def poll(self):
        """Advance internal bookkeeping; returns a status snapshot for the UI."""
        state = "idle"
        word = ""
        span = None
        if not self._finished:
            try:
                status = self._voice.Status
                stream = int(status.CurrentStreamNumber)
                if stream in self._stream_index:
                    self._current = self._stream_index[stream]
                    sentence = self._sentences[self._current]
                    pos = int(status.InputWordPosition)
                    if 0 <= pos < len(sentence):
                        # SAPI's reported length clips some words, so widen the
                        # position out to the surrounding whitespace instead.
                        left = sentence.rfind(" ", 0, pos + 1) + 1
                        right = sentence.find(" ", pos)
                        right = right if right != -1 else len(sentence)
                        word = sentence[left:right]
                        span = (left, right)
                running = int(status.RunningState)
            except Exception:
                running = SRSE_DONE

            self._pump()

            done_queueing = self._next_to_queue >= len(self._sentences)
            at_last = self._current >= len(self._sentences) - 1
            if running == SRSE_DONE and done_queueing and at_last:
                self._finished = True
                self._paused = False
            else:
                state = "paused" if self._paused else "speaking"

        return {
            "state": state,
            "index": self._current,
            "total": len(self._sentences),
            "sentence": self._sentences[self._current] if self._sentences and self._current < len(self._sentences) else "",
            "word": word,
            "span": span,
        }

    @property
    def busy(self):
        return not self._finished
