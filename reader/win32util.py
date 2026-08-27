"""Thin ctypes wrappers over the Win32 bits we need: DPI, cursor, clipboard, keys."""

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = wintypes.WPARAM

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

VK_CONTROL = 0x11
VK_MENU = 0x12       # Alt
VK_SHIFT = 0x10
VK_LWIN = 0x5B
VK_RWIN = 0x5C
VK_C = 0x43

KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1


# -- DPI ----------------------------------------------------------------------

def enable_dpi_awareness():
    """Make screen coordinates physical pixels, so hit-testing lands correctly.

    Must run before any window is created.
    """
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except AttributeError:
        pass
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE
        if ctypes.WinDLL("shcore").SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


# -- cursor / windows ---------------------------------------------------------

def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def foreground_window():
    return user32.GetForegroundWindow()


def window_pid(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_title(hwnd):
    length = user32.GetWindowTextLengthW(hwnd)
    if not length:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_at(x, y):
    return user32.WindowFromPoint(wintypes.POINT(x, y))


def find_window(title):
    """First visible top-level window with exactly this title."""
    match = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if user32.IsWindowVisible(hwnd) and window_title(hwnd) == title:
            match.append(hwnd)
            return False
        return True

    user32.EnumWindows(callback, 0)
    return match[0] if match else None


def single_instance(name):
    """Claim a named mutex. Returns (we_are_first, handle).

    The handle must stay referenced for the life of the process. A second copy
    matters here because global hotkeys are exclusive - the newer instance would
    silently fail to register any of them.
    """
    ERROR_ALREADY_EXISTS = 183
    handle = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS, handle


def focus_window(hwnd):
    """Bring a window back to the foreground so synthetic keys reach it."""
    if not hwnd:
        return False
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def nudge_accessibility(hwnd):
    """Ask a window for its UIA root object.

    Chromium (Edge, Vivaldi, Chrome) only builds its accessibility tree once a
    client asks for it. This is that ask, with a short timeout so an unresponsive
    window cannot stall the reader.
    """
    if not hwnd:
        return
    WM_GETOBJECT = 0x003D
    UIA_ROOT_OBJECT_ID = -25
    SMTO_ABORTIFHUNG = 0x0002
    result = ctypes.c_void_p()
    try:
        user32.SendMessageTimeoutW(
            hwnd, WM_GETOBJECT, 0, UIA_ROOT_OBJECT_ID,
            SMTO_ABORTIFHUNG, 120, ctypes.byref(result),
        )
    except Exception:
        pass


def set_no_activate(hwnd):
    """Stop a window stealing focus when clicked, so the reader keeps its target."""
    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    get_long = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_long = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_long.restype = ctypes.c_longlong if hasattr(user32, "GetWindowLongPtrW") else ctypes.c_long
    style = get_long(hwnd, GWL_EXSTYLE)
    set_long(hwnd, GWL_EXSTYLE, int(style) | WS_EX_NOACTIVATE)


# -- keyboard -----------------------------------------------------------------

class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _key_event(vk, up):
    return _INPUT(type=INPUT_KEYBOARD,
                  u=_INPUTUNION(ki=_KEYBDINPUT(wVk=vk, wScan=0,
                                               dwFlags=KEYEVENTF_KEYUP if up else 0,
                                               time=0, dwExtraInfo=0)))


def _send(events):
    if not events:
        return
    arr = (_INPUT * len(events))(*events)
    user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def _is_down(vk):
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def send_ctrl_c():
    """Send Ctrl+C to the focused window, neutralising held-down modifiers.

    Without this, firing from a Ctrl+Alt hotkey would deliver Ctrl+Alt+C.
    """
    stray = [vk for vk in (VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN) if _is_down(vk)]
    _send([_key_event(vk, True) for vk in stray])

    _send([_key_event(VK_CONTROL, False), _key_event(VK_C, False),
           _key_event(VK_C, True), _key_event(VK_CONTROL, True)])


# -- clipboard ----------------------------------------------------------------

def clipboard_sequence():
    """Bumps whenever anything is placed on the clipboard."""
    return user32.GetClipboardSequenceNumber()


def _open_clipboard(retries=12):
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def clipboard_text():
    if not _open_clipboard():
        return None
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return None
        ptr = kernel32.GlobalLock(ctypes.c_void_p(handle))
        if not ptr:
            return None
        try:
            return ctypes.c_wchar_p(ptr).value
        finally:
            kernel32.GlobalUnlock(ctypes.c_void_p(handle))
    except Exception:
        return None
    finally:
        user32.CloseClipboard()


def set_clipboard_text(text):
    if text is None:
        return False
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        size = (len(text) + 1) * ctypes.sizeof(ctypes.c_wchar)
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        ptr = kernel32.GlobalLock(ctypes.c_void_p(handle))
        if not ptr:
            kernel32.GlobalFree(ctypes.c_void_p(handle))
            return False
        ctypes.memmove(ptr, ctypes.create_unicode_buffer(text), size)
        kernel32.GlobalUnlock(ctypes.c_void_p(handle))
        # The clipboard owns the handle once SetClipboardData succeeds.
        if not user32.SetClipboardData(CF_UNICODETEXT, ctypes.c_void_p(handle)):
            kernel32.GlobalFree(ctypes.c_void_p(handle))
            return False
        return True
    finally:
        user32.CloseClipboard()


def copy_selection(timeout=0.6):
    """Ctrl+C the focused app and return what it copied, restoring the clipboard.

    Returns None when nothing was selected (detected via the clipboard sequence
    number, so an unchanged clipboard is never mistaken for a copy).
    """
    previous = clipboard_text()
    before = clipboard_sequence()
    send_ctrl_c()

    deadline = time.time() + timeout
    text = None
    while time.time() < deadline:
        time.sleep(0.04)
        if clipboard_sequence() != before:
            text = clipboard_text()
            break

    if text is not None and previous is not None and previous != text:
        set_clipboard_text(previous)
    return text
