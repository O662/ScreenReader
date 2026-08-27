"""ScreenReader - reads what you point at or highlight, anywhere on Windows.

    python screenreader.py              launch the control panel
    python screenreader.py --diagnose   report what UI Automation sees right now
    python screenreader.py --voices     list the installed voices
"""

import sys
import time

from reader import win32util as w

# Screen coordinates must be physical pixels before any window exists, otherwise
# hit-testing lands in the wrong place on a scaled display.
w.enable_dpi_awareness()


def list_voices():
    from reader.tts import Speaker, rate_to_speed

    speaker = Speaker()
    current = speaker.current_voice_id()
    print("Installed voices:\n")
    for voice_id, description in speaker.voices():
        marker = "*" if voice_id == current else " "
        print(f" {marker} {description}")
        print(f"     {voice_id}")
    print(f"\nCurrent speed: {rate_to_speed(speaker.rate):.2f}x (rate {speaker.rate})")


def diagnose():
    from reader.capture import TextCapture

    print("Move the mouse over the text you want to read.")
    for remaining in (3, 2, 1):
        print(f"  sampling in {remaining}...", end="\r", flush=True)
        time.sleep(1)
    print(" " * 30, end="\r")

    print(f"DPI awareness    : {w.enable_dpi_awareness()}")
    print(TextCapture().diagnose())


def main():
    args = set(sys.argv[1:])
    if {"--voices", "-v"} & args:
        return list_voices()
    if {"--diagnose", "-d"} & args:
        return diagnose()

    # Global hotkeys are exclusive, so a second copy would come up mute.
    first, _handle = w.single_instance("ScreenReader.SingleInstance.v1")
    if not first:
        existing = w.find_window("ScreenReader")
        if existing:
            w.focus_window(existing)
        print("ScreenReader is already running.")
        return

    from reader.app import App

    App().run()


if __name__ == "__main__":
    main()
