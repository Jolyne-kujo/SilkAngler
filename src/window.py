"""Read only the visible client area of the foreground game."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import PureWindowsPath

import cv2
import mss
import numpy as np

user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
TITLE = "Hollow Knight Silksong"


def api(lib, name, restype, *params):
    func = getattr(lib, name)
    func.argtypes = params
    func.restype = restype
    return func


def dpi():
    try:
        user.SetProcessDpiAwarenessContext(c.c_void_p(-4))
    except AttributeError:
        user.SetProcessDPIAware()


def ui_dpi():
    """Keep Tk 8.6's window metrics consistent while moving between monitors.

    Windows scales the UI as a unit. The capture thread inherits the process
    per-monitor context and still reads the game's physical client pixels.
    """
    try:
        user.SetThreadDpiAwarenessContext(c.c_void_p(-2))
    except AttributeError:
        # Older Windows versions only support process-level DPI awareness.
        pass


find = api(user, "FindWindowW", w.HWND, w.LPCWSTR, w.LPCWSTR)
front = api(user, "GetForegroundWindow", w.HWND)
minimized = api(user, "IsIconic", w.BOOL, w.HWND)
client_rect = api(user, "GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
to_screen = api(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
window_pid = api(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
open_process = api(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
image_path = api(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
close = api(kernel, "CloseHandle", w.BOOL, w.HANDLE)
key_state = api(user, "GetAsyncKeyState", c.c_short, c.c_int)


def game_window():
    hwnd = find("UnityWndClass", TITLE)
    if not hwnd:
        return None
    pid = w.DWORD()
    window_pid(hwnd, c.byref(pid))
    handle = open_process(0x1000, False, pid.value)  # Query image name only.
    if not handle:
        return None
    try:
        length = w.DWORD(32768)
        path = c.create_unicode_buffer(length.value)
        if image_path(handle, 0, path, c.byref(length)):
            if PureWindowsPath(path.value).name.lower() == TITLE.lower() + ".exe":
                return hwnd
    finally:
        close(handle)
    return None


def active(hwnd):
    return bool(hwnd and front() == hwnd and not minimized(hwnd))


def bounds(hwnd):
    rect, pos = w.RECT(), w.POINT()
    if not client_rect(hwnd, c.byref(rect)) or not to_screen(hwnd, c.byref(pos)):
        return None
    if rect.right < 640 or rect.bottom < 360:
        return None
    return dict(left=pos.x, top=pos.y, width=rect.right, height=rect.bottom)


class Screen:
    def __init__(self):
        self.grabber = mss.MSS()

    def read(self, hwnd):
        box = bounds(hwnd)
        if not box or not active(hwnd):
            return None
        raw = np.asarray(self.grabber.grab(box))
        if not active(hwnd):
            return None
        height, width = raw.shape[:2]
        # Normalize letterboxing and pillarboxing to the 16:9 play area.
        cw, ch = min(width, round(height * 16 / 9)), min(height, round(width * 9 / 16))
        x, y = (width - cw) // 2, (height - ch) // 2
        small = cv2.resize(raw[y:y + ch, x:x + cw], (960, 540), interpolation=cv2.INTER_LINEAR)
        return cv2.cvtColor(small, cv2.COLOR_BGRA2BGR)

    def close(self):
        self.grabber.close()
