"""System-wide hotkeys via RegisterHotKey, on a private message-loop thread.

RegisterHotKey binds the key to the thread that registered it, so that thread has
to own a message loop. Triggered actions are handed back as plain strings through
a callback and should be marshalled onto the UI thread by the caller.
"""

import ctypes
import threading
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_MODIFIERS = {
    "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
    "alt": MOD_ALT, "shift": MOD_SHIFT,
    "win": MOD_WIN, "super": MOD_WIN,
}

# Named keys that have no single-character spelling.
_NAMED_KEYS = {
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "escape": 0x1B, "esc": 0x1B,
    "tab": 0x09, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D,
    "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "plus": 0xBB, "equals": 0xBB, "minus": 0xBD,
    "comma": 0xBC, "period": 0xBE, "slash": 0xBF,
    "semicolon": 0xBA, "quote": 0xDE, "backtick": 0xC0,
    "lbracket": 0xDB, "rbracket": 0xDD, "backslash": 0xDC,
}
_NAMED_KEYS.update({f"f{n}": 0x6F + n for n in range(1, 25)})

# Punctuation spelled literally in a binding string.
_PUNCT_KEYS = {
    "+": 0xBB, "=": 0xBB, "-": 0xBD, ",": 0xBC, ".": 0xBE, "/": 0xBF,
    ";": 0xBA, "'": 0xDE, "`": 0xC0, "[": 0xDB, "]": 0xDD, "\\": 0xDC,
}


def parse(binding):
    """'ctrl+alt+r' -> (modifiers, virtual-key). Returns None if unparseable."""
    mods, vk = 0, None
    parts = [p.strip().lower() for p in binding.split("+") if p.strip()]
    # A trailing literal '+' leaves an empty tail: "ctrl+alt++"
    if binding.rstrip().endswith("+") and parts:
        parts.append("+")
    for part in parts:
        if part in _MODIFIERS:
            mods |= _MODIFIERS[part]
        elif part in _NAMED_KEYS:
            vk = _NAMED_KEYS[part]
        elif part in _PUNCT_KEYS:
            vk = _PUNCT_KEYS[part]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            return None
    if vk is None or mods == 0:
        # Require a modifier: a bare key would swallow normal typing.
        return None
    return mods, vk


class HotkeyManager:
    """Registers bindings and calls `on_action(name)` from its own thread."""

    def __init__(self, on_action):
        self._on_action = on_action
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()
        self._bindings = {}      # hotkey id -> action name
        self.failed = {}         # action name -> binding that would not register
        self.registered = {}     # action name -> binding
        self._pending = []

    def start(self, bindings):
        """`bindings` maps action name -> binding string."""
        self._pending = list(bindings.items())
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=5)
        return not self.failed

    def _run(self):
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        for index, (action, binding) in enumerate(self._pending, start=1):
            parsed = parse(binding)
            if parsed is None:
                self.failed[action] = binding
                continue
            mods, vk = parsed
            if user32.RegisterHotKey(None, index, mods | MOD_NOREPEAT, vk):
                self._bindings[index] = action
                self.registered[action] = binding
            else:
                # Almost always means another application already owns the combo.
                self.failed[action] = binding
        self._ready.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                action = self._bindings.get(msg.wParam)
                if action:
                    try:
                        self._on_action(action)
                    except Exception:
                        pass

        for hotkey_id in self._bindings:
            user32.UnregisterHotKey(None, hotkey_id)

    def stop(self):
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread_id = None
