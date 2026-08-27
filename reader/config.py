"""Settings, persisted to %APPDATA%\\ScreenReader\\config.json."""

import json
import os

CONFIG_DIR = os.path.join(
    os.environ.get("APPDATA", os.path.expanduser("~")), "ScreenReader"
)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULT_HOTKEYS = {
    "read": "ctrl+alt+r",
    "stop": "ctrl+alt+x",
    # Ctrl+Alt+Space is commonly taken already, so pause lives on P.
    "pause": "ctrl+alt+p",
    "next": "ctrl+alt+period",
    "prev": "ctrl+alt+comma",
    "faster": "ctrl+alt+equals",
    "slower": "ctrl+alt+minus",
    "louder": "ctrl+alt+rbracket",
    "quieter": "ctrl+alt+lbracket",
    "clipboard": "ctrl+alt+v",
    "document": "ctrl+alt+a",
}

# Shown in the UI cheat sheet, in this order. Labels stay short: the panel lays
# them out in two columns.
HOTKEY_LABELS = [
    ("read", "Read"),
    ("pause", "Pause"),
    ("stop", "Stop"),
    ("prev", "Prev sentence"),
    ("next", "Next sentence"),
    ("slower", "Slower"),
    ("faster", "Faster"),
    ("quieter", "Quieter"),
    ("louder", "Louder"),
    ("document", "Whole page"),
    ("clipboard", "Copy + read"),
]

DEFAULTS = {
    "voice_id": None,
    "rate": 1,               # SAPI rate, -10..10
    "volume": 100,
    "speak_math": True,
    "trim_ui_text": True,
    "auto_read_selection": False,
    "always_on_top": True,
    "hotkeys": dict(DEFAULT_HOTKEYS),
}


def load():
    settings = dict(DEFAULTS)
    settings["hotkeys"] = dict(DEFAULT_HOTKEYS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as handle:
            stored = json.load(handle)
    except (OSError, ValueError):
        return settings

    for key, value in stored.items():
        if key == "hotkeys" and isinstance(value, dict):
            settings["hotkeys"].update(value)
        elif key in DEFAULTS:
            settings[key] = value
    return settings


def save(settings):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as handle:
            json.dump(settings, handle, indent=2)
        return True
    except OSError:
        return False


_KEY_NAMES = {
    "period": ".", "comma": ",", "equals": "+", "plus": "+", "minus": "-",
    "space": "Space", "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift",
    "win": "Win", "slash": "/", "backtick": "`", "semicolon": ";",
    "quote": "'", "enter": "Enter", "escape": "Esc",
    "lbracket": "[", "rbracket": "]",
}


def _parts(binding):
    return [_KEY_NAMES.get(p, p.upper() if len(p) == 1 else p.capitalize())
            for p in binding.split("+") if p]


def pretty(binding):
    """'ctrl+alt+period' -> 'Ctrl + Alt + .'"""
    return " + ".join(_parts(binding))


def compact(binding):
    """'ctrl+alt+period' -> 'Ctrl+Alt+.'"""
    return "+".join(_parts(binding))
