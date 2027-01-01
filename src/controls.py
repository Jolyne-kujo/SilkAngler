"""Foreground-only scan-code input. Releases are sent even when focus was lost."""
import ctypes as c
from ctypes import wintypes as w
import time
from window import user, api, active, key_state

VK = {"Space": 0x20, "Up": 0x26, "Down": 0x28, "Left": 0x25, "Right": 0x27,
      "Shift": 0xA0, "Ctrl": 0xA2}
F8, F9, ESC = 0x77, 0x78, 0x1B


def down(vk):
    return bool(key_state(vk) & 0x8000)


class Halt(Exception):
    """A normal, visible end to a run."""


class Keyboard(c.Structure):
    _fields_ = [("vk", w.WORD), ("scan", w.WORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", c.c_size_t)]


class Mouse(c.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD),
                ("flags", w.DWORD), ("time", w.DWORD), ("extra", c.c_size_t)]


class Data(c.Union):
    _fields_ = [("keyboard", Keyboard), ("mouse", Mouse)]


class Input(c.Structure):
    _fields_ = [("kind", w.DWORD), ("data", Data)]


send = api(user, "SendInput", w.UINT, w.UINT, c.POINTER(Input), c.c_int)
scan_code = api(user, "MapVirtualKeyW", w.UINT, w.UINT, w.UINT)


def vk_for(key):
    if key in VK:
        return VK[key]
    if len(key) == 1 and key.isascii() and key.isalnum():
        return ord(key.upper())
    raise ValueError("不支持的按键")


def emit(vk, release):
    scan = scan_code(vk, 0)
    if not scan:
        raise Halt("无法识别这个按键，请换一个键。")
    flags = 8 | (2 if release else 0) | (1 if 0x25 <= vk <= 0x28 else 0)
    event = Input(1, Data(keyboard=Keyboard(0, scan, flags, 0, 0)))
    if send(1, c.byref(event), c.sizeof(event)) != 1:
        raise Halt("游戏未接收键盘输入。请检查游戏和助手的运行权限。")


class Keys:
    def __init__(self, hwnd, stop):
        self.hwnd = hwnd
        self.stop = stop
        self.held = []
        self.deadline = float("inf")

    def check(self):
        if self.stop.is_set() or down(F9) or down(ESC):
            raise Halt("手动停止。")
        if time.monotonic() >= self.deadline:
            raise Halt("设定时间已到。")
        if not active(self.hwnd):
            raise Halt("已切出游戏。切回后按 F8 重新开始。")
        if down(0x12) or down(0x5B) or down(0x5C) or (down(0x11) and 0xA2 not in self.held):
            raise Halt("检测到系统组合键，已停止。")

    def pause(self, seconds):
        end = time.monotonic() + seconds
        while True:
            self.check()
            remaining = min(self.deadline, end) - time.monotonic()
            if remaining <= 0:
                self.check()
                return
            self.stop.wait(min(.009, remaining))

    def press(self, key):
        vk = vk_for(key)
        self.check()
        if vk in self.held or down(vk):
            raise Halt(f"{key} 已被按住，请松开后再启动。")
        emit(vk, False)
        self.held.append(vk)

    def release(self, key):
        vk = vk_for(key)
        if vk in self.held:
            emit(vk, True)
            self.held.remove(vk)

    def release_all(self):
        for vk in self.held[::-1]:
            try:
                emit(vk, True)
            except Halt:
                continue
            self.held.remove(vk)
        if self.held:
            raise Halt("按键释放失败，请手动按下并松开相关键。")

    def tap(self, key, length):
        self.press(key)
        try:
            self.pause(length)
        finally:
            self.release(key)
