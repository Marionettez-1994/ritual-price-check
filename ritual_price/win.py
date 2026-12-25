"""Windows parts: global hotkeys and reading the screen. Nothing is ever sent to the game."""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes as w
from typing import Callable

from PySide6.QtGui import QImage

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)


def _declare(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype, fn.argtypes = result, list(args)


_declare(user32, "GetForegroundWindow", w.HWND)
_declare(user32, "GetClientRect", w.BOOL, w.HWND, ctypes.POINTER(w.RECT))
_declare(user32, "ClientToScreen", w.BOOL, w.HWND, ctypes.POINTER(w.POINT))
_declare(user32, "GetDC", w.HDC, w.HWND)
_declare(user32, "ReleaseDC", ctypes.c_int, w.HWND, w.HDC)
_declare(user32, "SetWindowPos", w.BOOL, w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         ctypes.c_int, w.UINT)
_declare(user32, "RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_declare(user32, "UnregisterHotKey", w.BOOL, w.HWND, ctypes.c_int)
_declare(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_declare(user32, "PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_declare(kernel32, "GetCurrentThreadId", w.DWORD)
_declare(gdi32, "CreateCompatibleDC", w.HDC, w.HDC)
_declare(gdi32, "CreateCompatibleBitmap", w.HBITMAP, w.HDC, ctypes.c_int, ctypes.c_int)
_declare(gdi32, "SelectObject", w.HGDIOBJ, w.HDC, w.HGDIOBJ)
_declare(gdi32, "BitBlt", w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
         w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD)
_declare(gdi32, "GetDIBits", ctypes.c_int, w.HDC, w.HBITMAP, w.UINT, w.UINT, ctypes.c_void_p,
         ctypes.c_void_p, w.UINT)
_declare(gdi32, "DeleteObject", w.BOOL, w.HGDIOBJ)
_declare(gdi32, "DeleteDC", w.BOOL, w.HDC)


class _BitmapInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("width", w.LONG), ("height", w.LONG), ("planes", w.WORD),
                ("bits", w.WORD), ("compression", w.DWORD), ("image", w.DWORD), ("xppm", w.LONG),
                ("yppm", w.LONG), ("used", w.DWORD), ("important", w.DWORD), ("colors", w.DWORD * 3)]


def foreground_area() -> tuple[int, int, int, int] | None:
    """Client area (left, top, width, height) of the window in front, in physical pixels."""
    hwnd = user32.GetForegroundWindow()
    rect, origin = w.RECT(), w.POINT(0, 0)
    if not hwnd or not user32.GetClientRect(hwnd, ctypes.byref(rect)) \
            or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    if rect.right < 640 or rect.bottom < 480:
        return None
    return origin.x, origin.y, rect.right, rect.bottom


def grab(left: int, top: int, width: int, height: int) -> QImage:
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, width, height)
    old = gdi32.SelectObject(memory, bitmap)
    try:
        ok = gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, 0x00CC0020)
        gdi32.SelectObject(memory, old)
        info = _BitmapInfo(size=40, width=width, height=-height, planes=1, bits=32)
        buffer = ctypes.create_string_buffer(width * height * 4)
        if not ok or gdi32.GetDIBits(memory, bitmap, 0, height, buffer, ctypes.byref(info), 0) != height:
            raise OSError("screen capture failed")
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
    return QImage(buffer.raw, width, height, width * 4, QImage.Format.Format_RGB32).copy()


def place_on_top(hwnd: int, left: int, top: int, width: int, height: int) -> None:
    """Position a window in physical pixels, above others, without taking focus."""
    user32.SetWindowPos(hwnd, w.HWND(-1), left, top, width, height, 0x0010)  # SWP_NOACTIVATE


MODIFIERS = {"alt": 1, "ctrl": 2, "shift": 4}
WM_HOTKEY, WM_QUIT, MOD_NOREPEAT = 0x0312, 0x0012, 0x4000


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'shift+f7' -> (modifier flags, virtual key)."""
    *mods, key = [p.strip().lower() for p in spec.split("+")]
    if any(m not in MODIFIERS for m in mods):
        raise ValueError(f"ไม่รู้จักปุ่ม '{spec}'")
    flags = sum(MODIFIERS[m] for m in set(mods))
    if key[:1] == "f" and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        return flags, 0x6F + int(key[1:])
    if len(key) == 1 and key.isascii() and key.isalnum():
        if not flags:
            raise ValueError("ตัวอักษรต้องใช้คู่กับ ctrl, alt หรือ shift")
        return flags, ord(key.upper())
    raise ValueError(f"ไม่รู้จักปุ่ม '{spec}'")


class Hotkeys:
    """Registers hotkeys on a thread of its own; callbacks run on that thread."""

    def __init__(self, bindings: dict[str, Callable[[], None]]) -> None:
        self._bindings = [(spec, *parse_hotkey(spec), callback) for spec, callback in bindings.items()]
        self._ready = threading.Event()
        self._thread_id = 0
        self.failed: list[str] = []
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(5)

    def _run(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        for i, (spec, mods, key, _) in enumerate(self._bindings, start=1):
            if not user32.RegisterHotKey(None, i, mods | MOD_NOREPEAT, key):
                self.failed.append(spec)
        self._ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self._bindings[msg.wParam - 1][3]()
                except Exception:
                    log.exception("hotkey failed")
        for i in range(1, len(self._bindings) + 1):
            user32.UnregisterHotKey(None, i)

    def stop(self) -> None:
        if self._thread.is_alive():
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(3)
