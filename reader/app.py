"""The control panel and the wiring between hotkeys, capture and speech.

Three threads are involved:
  * the Tk thread owns the UI and the SAPI voice,
  * a capture thread owns the UI Automation client (COM objects are not free to
    move between threads, and a UIA hit-test can take a few hundred ms),
  * the hotkey thread owns a message loop for RegisterHotKey.
The two background threads only ever post onto queues that the Tk thread drains.
"""

import os
import queue
import threading
import tkinter as tk
from tkinter import ttk

from . import config, textclean
from . import win32util as w
from .capture import (MODE_AUTO, MODE_CLIPBOARD, MODE_DOCUMENT, MODE_SELECTION,
                      TextCapture)
from .tts import MAX_RATE, MIN_RATE, Speaker, rate_to_speed

BG = "#1b1d21"
PANEL = "#25282e"
EDGE = "#33373f"
FG = "#e8eaed"
MUTED = "#9aa0a6"
ACCENT = "#4c9aff"
GREEN = "#3fb950"
AMBER = "#d29922"
RED = "#f85149"

FONT = "Segoe UI"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def icon_path():
    return os.path.join(PROJECT_ROOT, "assets", "screenreader.ico")


class App:
    def __init__(self):
        self.settings = config.load()
        self.speaker = Speaker()
        self.speaker.rate = self.settings["rate"]
        self.speaker.volume = self.settings["volume"]
        if self.settings["voice_id"]:
            self.speaker.set_voice(self.settings["voice_id"])

        self.requests = queue.Queue()
        self.results = queue.Queue()
        self.commands = queue.Queue()

        self._last_shown_sentence = None
        self._last_auto_text = None
        self._auto_pending = False
        self._status_hold = 0
        self._status_text = "Idle"

        # Where to read from when the pointer is over our own panel - which is
        # exactly what happens when the Read button is clicked.
        self._pid = os.getpid()
        self._last_point = w.cursor_pos()
        self._last_foreground = w.foreground_window()

        self._build_ui()

        self.capture_thread = threading.Thread(
            target=self._capture_worker, name="capture", daemon=True
        )
        self.capture_thread.start()

        self.hotkeys = None
        self._start_hotkeys()
        self._refresh_hotkey_hint()

        self.root.after(60, self._tick)

    # -- UI -------------------------------------------------------------------

    def _build_ui(self):
        self.root = tk.Tk()
        self.root.title("ScreenReader")
        try:
            self.root.iconbitmap(icon_path())
        except Exception:
            pass  # Running without the assets folder is not worth failing over.
        self.root.configure(bg=BG)
        self.root.minsize(460, 680)
        self.root.geometry("500x945")
        if self.settings["always_on_top"]:
            self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)

        outer = tk.Frame(self.root, bg=BG, padx=16, pady=14)
        outer.pack(fill="both", expand=True)

        header = tk.Frame(outer, bg=BG)
        header.pack(fill="x")
        tk.Label(header, text="ScreenReader", bg=BG, fg=FG,
                 font=(FONT, 15, "bold")).pack(side="left")
        self.state_dot = tk.Label(header, text="●", bg=BG, fg=MUTED,
                                  font=(FONT, 13))
        self.state_dot.pack(side="right")
        self.state_label = tk.Label(header, text="Idle", bg=BG, fg=MUTED,
                                    font=(FONT, 10))
        self.state_label.pack(side="right", padx=(0, 6))

        # -- transport
        controls = tk.Frame(outer, bg=BG)
        controls.pack(fill="x", pady=(14, 8))
        self.read_button = self._button(
            controls, "▶  Read", self.on_read, primary=True
        )
        self.read_button.pack(side="left", fill="x", expand=True)
        self.pause_button = self._button(controls, "⏸  Pause", self.on_pause)
        self.pause_button.pack(side="left", fill="x", expand=True, padx=6)
        self._button(controls, "⏹  Stop", self.on_stop).pack(
            side="left", fill="x", expand=True
        )

        nav = tk.Frame(outer, bg=BG)
        nav.pack(fill="x")
        self._button(nav, "◀  Prev", lambda: self.on_skip(-1), small=True).pack(
            side="left", fill="x", expand=True
        )
        self._button(nav, "Next  ▶", lambda: self.on_skip(1), small=True).pack(
            side="left", fill="x", expand=True, padx=6
        )
        self._button(nav, "Whole page", self.on_read_page, small=True).pack(
            side="left", fill="x", expand=True
        )

        # -- what is being read
        card = tk.Frame(outer, bg=PANEL, highlightbackground=EDGE,
                        highlightthickness=1)
        self.preview = tk.Text(
            # width is deliberately tiny: pack(fill) sizes it, and the default of
            # 80 characters would otherwise force the whole panel wide.
            card, height=4, width=20, wrap="word", bg=PANEL, fg=FG, bd=0,
            font=(FONT, 11), padx=12, pady=10, relief="flat",
            highlightthickness=0, cursor="arrow",
        )
        self.preview.pack(fill="both", expand=True)
        self.preview.tag_configure("word", background=ACCENT, foreground="#0b0d10")
        self.preview.tag_configure("idle", foreground=MUTED)
        self.preview.configure(state="disabled")

        self.progress = tk.Label(outer, text="", bg=BG, fg=MUTED, font=(FONT, 9),
                                 anchor="w")

        # -- speed and volume, side by side to keep the panel short
        sliders = tk.Frame(outer, bg=BG)
        sliders.grid_columnconfigure(0, weight=1, uniform="slider")
        sliders.grid_columnconfigure(1, weight=1, uniform="slider")

        self.rate_var = tk.IntVar(value=self.settings["rate"])
        self.speed_label, self.speed_scale = self._slider(
            sliders, 0, "Speed", self.rate_var, MIN_RATE, MAX_RATE, self.on_speed)

        self.volume_var = tk.IntVar(value=self.settings["volume"])
        self.volume_label, self.volume_scale = self._slider(
            sliders, 1, "Volume", self.volume_var, 0, 100, self.on_volume)

        # -- voice
        voice_row = tk.Frame(outer, bg=BG)
        tk.Label(voice_row, text="Voice", bg=BG, fg=FG,
                 font=(FONT, 10, "bold")).pack(anchor="w")

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("SR.TCombobox", fieldbackground=PANEL, background=PANEL,
                        foreground=FG, arrowcolor=FG, bordercolor=EDGE,
                        lightcolor=PANEL, darkcolor=PANEL, padding=6)
        # A readonly combobox ignores the plain configure() colours.
        style.map("SR.TCombobox",
                  fieldbackground=[("readonly", PANEL)],
                  background=[("readonly", PANEL), ("active", EDGE)],
                  foreground=[("readonly", FG)],
                  selectbackground=[("readonly", PANEL)],
                  selectforeground=[("readonly", FG)],
                  bordercolor=[("readonly", EDGE)],
                  arrowcolor=[("readonly", FG)])
        # The dropdown itself is a classic Tk listbox, reachable only this way.
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", FG)
        self.root.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#0b0d10")
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 10))
        self.voices = self.speaker.voices()
        self.voice_box = ttk.Combobox(
            voice_row, values=[d for _, d in self.voices], state="readonly",
            style="SR.TCombobox", font=(FONT, 10),
        )
        current = self.speaker.current_voice_id()
        for index, (vid, _) in enumerate(self.voices):
            if vid == current:
                self.voice_box.current(index)
                break
        else:
            if self.voices:
                self.voice_box.current(0)
        self.voice_box.pack(fill="x", pady=(4, 0))
        self.voice_box.bind("<<ComboboxSelected>>", self.on_voice)

        # -- options
        options = tk.Frame(outer, bg=BG)
        self.math_var = tk.BooleanVar(value=self.settings["speak_math"])
        self.trim_var = tk.BooleanVar(value=self.settings["trim_ui_text"])
        self.auto_var = tk.BooleanVar(value=self.settings["auto_read_selection"])
        self.top_var = tk.BooleanVar(value=self.settings["always_on_top"])
        self._check(options, "Speak maths symbols", self.math_var).pack(anchor="w")
        self._check(options, "Trim browser UI text", self.trim_var).pack(anchor="w")
        self._check(options, "Auto-read when I highlight", self.auto_var).pack(anchor="w")
        self._check(options, "Always on top", self.top_var,
                    self.on_topmost).pack(anchor="w")

        self.hotkey_grid = tk.Frame(outer, bg=BG)

        # Pack bottom-up: each fixed-height row claims its space first and the
        # preview card absorbs whatever is left, so the shortcut list at the
        # bottom can never be squeezed off the window.
        self.hotkey_grid.pack(side="bottom", fill="x", pady=(12, 0))
        options.pack(side="bottom", fill="x", pady=(12, 0))
        voice_row.pack(side="bottom", fill="x", pady=(10, 0))
        sliders.pack(side="bottom", fill="x", pady=(12, 0))
        self.progress.pack(side="bottom", fill="x")
        card.pack(fill="both", expand=True, pady=12)

        self.on_speed()
        self.on_volume()
        self._set_preview("Point at a paragraph or highlight some text, "
                          "then press Read.", idle=True)

        # Clicking the panel should not pull focus away from the page being read.
        self.root.update_idletasks()
        try:
            frame = self.root.wm_frame()
            w.set_no_activate(int(frame, 16) if isinstance(frame, str) else int(frame))
        except Exception:
            pass

    def _slider(self, parent, column, title, variable, low, high, command):
        """One titled slider with a live value readout, gridded into `column`."""
        holder = tk.Frame(parent, bg=BG)
        holder.grid(row=0, column=column, sticky="ew",
                    padx=(0, 8) if column == 0 else (8, 0))
        head = tk.Frame(holder, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text=title, bg=BG, fg=FG,
                 font=(FONT, 10, "bold")).pack(side="left")
        value = tk.Label(head, text="", bg=BG, fg=ACCENT, font=(FONT, 10, "bold"))
        value.pack(side="right")
        scale = tk.Scale(
            holder, from_=low, to=high, orient="horizontal", variable=variable,
            command=command, showvalue=False,
            # Tk paints the slider itself in the widget background colour, so bg
            # is the thumb: leave it at the accent or the control looks empty.
            bg=ACCENT, fg=FG, troughcolor=PANEL, activebackground="#7fb5ff",
            highlightthickness=0, bd=0, sliderrelief="flat", sliderlength=26,
            width=14, length=80,
        )
        scale.pack(fill="x")
        return value, scale

    def _button(self, parent, text, command, primary=False, small=False):
        return tk.Button(
            parent, text=text, command=command,
            bg=ACCENT if primary else PANEL, fg="#0b0d10" if primary else FG,
            activebackground=ACCENT if primary else EDGE,
            activeforeground="#0b0d10" if primary else FG,
            font=(FONT, 9 if small else 10, "bold" if primary else "normal"),
            relief="flat", bd=0, padx=6, pady=6 if small else 9,
            cursor="hand2", highlightthickness=0,
        )

    def _check(self, parent, text, variable, command=None):
        return tk.Checkbutton(
            parent, text=text, variable=variable, command=command,
            bg=BG, fg=FG, selectcolor=PANEL, activebackground=BG,
            activeforeground=FG, font=(FONT, 9), bd=0, highlightthickness=0,
            anchor="w", cursor="hand2",
        )

    # -- helpers --------------------------------------------------------------

    def _set_preview(self, text, idle=False, span=None):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text, ("idle",) if idle else ())
        if span:
            start, end = span
            self.preview.tag_add("word", f"1.0+{start}c", f"1.0+{end}c")
        self.preview.configure(state="disabled")

    def _status(self, text, colour=MUTED, hold=0):
        self._status_text = text
        self.state_label.configure(text=text, fg=colour)
        self.state_dot.configure(fg=colour)
        self._status_hold = hold

    # -- keeping track of what to read ----------------------------------------

    def _foreign(self, hwnd):
        """True when `hwnd` belongs to some other application."""
        return bool(hwnd) and w.window_pid(hwnd) != self._pid

    def _update_target(self):
        x, y = w.cursor_pos()
        if self._foreign(w.window_at(x, y)):
            self._last_point = (x, y)
        foreground = w.foreground_window()
        if self._foreign(foreground):
            self._last_foreground = foreground

    def _target_point(self):
        """The point to read from, ignoring our own window."""
        x, y = w.cursor_pos()
        if self._foreign(w.window_at(x, y)):
            return x, y
        return self._last_point

    # -- actions --------------------------------------------------------------

    def on_read(self):
        self._request(MODE_AUTO)

    def on_read_page(self):
        self._request(MODE_DOCUMENT)

    def on_read_clipboard(self):
        self._request(MODE_CLIPBOARD)

    def _request(self, mode, point=None, tag="read"):
        if point is None:
            point = self._target_point()
        if mode == MODE_CLIPBOARD:
            # Ctrl+C lands on whatever holds focus, so hand it back to the page.
            w.focus_window(self._last_foreground)
        self._status("Looking...", AMBER)
        self.requests.put((tag, mode, point, True))

    def on_pause(self):
        if not self.speaker.busy:
            self.on_read()
            return
        self.speaker.toggle_pause()

    def on_stop(self):
        self.speaker.stop()
        self._status("Idle")
        self._set_preview("Stopped.", idle=True)
        self.progress.configure(text="")

    def on_skip(self, delta):
        if self.speaker.busy:
            self.speaker.skip(delta)

    def on_speed(self, _event=None):
        rate = self.rate_var.get()
        self.speaker.rate = rate
        self.speed_label.configure(text=f"{rate_to_speed(rate):.2f}×")
        self.settings["rate"] = rate

    def on_volume(self, _event=None):
        level = self.volume_var.get()
        # SAPI applies this mid-sentence, like the rate.
        self.speaker.volume = level
        self.volume_label.configure(text=f"{level}%")
        self.settings["volume"] = level

    def nudge_volume(self, delta):
        self.volume_var.set(max(0, min(100, self.volume_var.get() + delta)))
        self.on_volume()
        self._status(f"Volume {self.volume_var.get()}%", ACCENT, hold=12)

    def nudge_speed(self, delta):
        self.rate_var.set(max(MIN_RATE, min(MAX_RATE, self.rate_var.get() + delta)))
        self.on_speed()
        self._status(f"Speed {rate_to_speed(self.rate_var.get()):.2f}×",
                     ACCENT, hold=12)

    def on_voice(self, _event=None):
        index = self.voice_box.current()
        if 0 <= index < len(self.voices):
            voice_id = self.voices[index][0]
            if self.speaker.set_voice(voice_id):
                self.settings["voice_id"] = voice_id
            else:
                self._status("Voice failed", RED, hold=40)

    def on_topmost(self):
        self.settings["always_on_top"] = self.top_var.get()
        self.root.attributes("-topmost", self.top_var.get())

    # -- background workers ---------------------------------------------------

    def _capture_worker(self):
        try:
            capture = TextCapture()
        except Exception as exc:
            self.results.put(("error", None, f"UI Automation unavailable: {exc}"))
            return
        while True:
            item = self.requests.get()
            if item is None:
                return
            tag, mode, point, allow_clipboard = item
            try:
                if tag == "diagnose":
                    self.results.put((tag, capture.diagnose(point), None))
                else:
                    self.results.put(
                        (tag, capture.grab(mode, point, allow_clipboard), None)
                    )
            except Exception as exc:
                self.results.put((tag, None, str(exc)))

    def _start_hotkeys(self):
        from .hotkeys import HotkeyManager

        actions = {
            "read": lambda: self._request(MODE_AUTO),
            "stop": self.on_stop,
            "pause": self.on_pause,
            "next": lambda: self.on_skip(1),
            "prev": lambda: self.on_skip(-1),
            "faster": lambda: self.nudge_speed(1),
            "slower": lambda: self.nudge_speed(-1),
            "louder": lambda: self.nudge_volume(10),
            "quieter": lambda: self.nudge_volume(-10),
            "clipboard": self.on_read_clipboard,
            "document": self.on_read_page,
        }
        self._hotkey_actions = actions
        self.hotkeys = HotkeyManager(self.commands.put)
        self.hotkeys.start(self.settings["hotkeys"])

    def _refresh_hotkey_hint(self):
        """Lay the shortcuts out as two key/label column pairs.

        A grid rather than a padded string: proportional text cannot be aligned
        by padding, and monospacing the whole block makes it too wide to fit.
        """
        for child in self.hotkey_grid.winfo_children():
            child.destroy()

        failed = getattr(self.hotkeys, "failed", {})
        entries = []
        for action, label in config.HOTKEY_LABELS:
            binding = self.settings["hotkeys"].get(action)
            if binding:
                taken = action in failed
                entries.append((config.compact(binding), label, taken))

        rows = (len(entries) + 1) // 2
        for index, (key, label, taken) in enumerate(entries):
            row, pair = index % rows, index // rows
            colour = RED if taken else MUTED
            tk.Label(self.hotkey_grid, text=key, bg=BG, fg=colour,
                     font=("Consolas", 8), anchor="w").grid(
                row=row, column=pair * 2, sticky="w", padx=(0 if pair == 0 else 10, 6))
            tk.Label(self.hotkey_grid,
                     text=label + (" (in use)" if taken else ""),
                     bg=BG, fg=colour, font=(FONT, 8), anchor="w").grid(
                row=row, column=pair * 2 + 1, sticky="w")

        if failed:
            self._status("Some hotkeys taken", AMBER, hold=200)

    # -- main loop ------------------------------------------------------------

    def _tick(self):
        while True:
            try:
                action = self.commands.get_nowait()
            except queue.Empty:
                break
            handler = self._hotkey_actions.get(action)
            if handler:
                handler()

        while True:
            try:
                tag, payload, error = self.results.get_nowait()
            except queue.Empty:
                break
            self._handle_result(tag, payload, error)

        self._update_target()
        status = self.speaker.poll()
        self._render(status)
        self._maybe_auto_read(status)
        self.root.after(60, self._tick)

    def _handle_result(self, tag, payload, error):
        if tag == "diagnose":
            self._show_diagnostics(payload or error or "no result")
            return
        if error:
            self._status("Capture failed", RED, hold=100)
            self._set_preview(f"Could not read the screen:\n{error}", idle=True)
            return
        if tag == "auto":
            self._auto_pending = False
            if payload and payload.text:
                cleaned = textclean.clean(payload.text, self.math_var.get())
                if cleaned and cleaned != self._last_auto_text:
                    self._last_auto_text = cleaned
                    self._speak(cleaned, payload.source)
            return
        if not payload or not payload.text:
            self._status("Nothing found", AMBER, hold=100)
            self._set_preview(
                "No text found there. Point directly at a paragraph, or "
                "highlight the text you want and press Read again.", idle=True)
            return
        text = payload.text
        if payload.source in ("point", "document") and self.trim_var.get():
            text = textclean.trim_trailing_ui(text)
        cleaned = textclean.clean(text, self.math_var.get())
        self._last_auto_text = cleaned
        self._speak(cleaned, payload.source)

    def _speak(self, cleaned, source):
        sentences = textclean.split_sentences(cleaned)
        if not sentences:
            self._status("Nothing to read", AMBER, hold=100)
            return
        self.speaker.speak(sentences)
        label = {"selection": "Reading highlight", "point": "Reading from pointer",
                 "document": "Reading page", "clipboard": "Reading copied text"}
        self._status(label.get(source, "Reading"), GREEN)
        self._last_shown_sentence = None

    _READING_LABELS = {"Reading", "Reading highlight", "Reading from pointer",
                       "Reading page", "Reading copied text"}

    def _render(self, status):
        state = status["state"]
        if self._status_hold > 0:
            self._status_hold -= 1

        if state == "speaking":
            if self._status_hold == 0 and self._status_text not in self._READING_LABELS:
                self._status("Reading", GREEN)
            self.pause_button.configure(text="⏸  Pause")
            sentence = status["sentence"]
            if sentence != self._last_shown_sentence:
                self._last_shown_sentence = sentence
                self._set_preview(sentence)
            if status["span"]:
                self.preview.tag_remove("word", "1.0", "end")
                start, end = status["span"]
                self.preview.tag_add("word", f"1.0+{start}c", f"1.0+{end}c")
            self.progress.configure(
                text=f"Sentence {status['index'] + 1} of {status['total']}"
            )
        elif state == "paused":
            self._status("Paused", AMBER)
            self.pause_button.configure(text="▶  Resume")
        else:
            self.pause_button.configure(text="⏸  Pause")
            if self._status_hold == 0 and self._status_text in self._READING_LABELS:
                self._status("Idle")

    def _maybe_auto_read(self, status):
        """Poll for a fresh highlight when auto-read is on."""
        if not self.auto_var.get() or status["state"] != "idle":
            return
        if self._auto_pending:
            return
        self._auto_tick = getattr(self, "_auto_tick", 0) + 1
        if self._auto_tick % 12:      # roughly every 700 ms
            return
        self._auto_pending = True
        # No clipboard fallback here: it would fire Ctrl+C several times a second.
        self.requests.put(("auto", MODE_SELECTION, self._target_point(), False))

    # -- diagnostics ----------------------------------------------------------

    def diagnose(self):
        self.requests.put(("diagnose", None, w.cursor_pos(), False))

    def _show_diagnostics(self, report):
        window = tk.Toplevel(self.root)
        window.title("ScreenReader diagnostics")
        window.configure(bg=BG)
        box = tk.Text(window, bg=PANEL, fg=FG, font=("Consolas", 9), wrap="none",
                      bd=0, padx=12, pady=12, width=100, height=22)
        box.pack(fill="both", expand=True)
        box.insert("1.0", report)
        box.configure(state="disabled")

    # -- lifecycle ------------------------------------------------------------

    def quit(self):
        self.settings["speak_math"] = self.math_var.get()
        self.settings["trim_ui_text"] = self.trim_var.get()
        self.settings["auto_read_selection"] = self.auto_var.get()
        self.settings["always_on_top"] = self.top_var.get()
        config.save(self.settings)
        try:
            self.speaker.stop()
        except Exception:
            pass
        if self.hotkeys:
            self.hotkeys.stop()
        self.requests.put(None)
        self.root.destroy()

    def run(self):
        self.root.mainloop()
