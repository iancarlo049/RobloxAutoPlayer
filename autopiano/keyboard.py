"""Keyboard injection backends (pure standard library).

* Linux  -> /dev/uinput virtual keyboard. Works on Wayland *and* X11, and with
            Roblox running through Sober / Wine, because the keys look like a
            real keyboard to the compositor.
* Windows -> SendInput with hardware scancodes (what Roblox listens to).
* DryRun -> prints keys instead of pressing them (for testing).
"""
from __future__ import annotations

import os
import struct
import sys
import time

from .keymap import KEYCODES, SHIFT, CTRL


class Keyboard:
    def down(self, code: int): ...
    def up(self, code: int): ...
    def close(self): ...

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class DryRunKeyboard(Keyboard):
    def __init__(self, out=None):
        self.out = out or sys.stdout or open(os.devnull, "w")  # no stdout in the .exe
        self._names = {v: k for k, v in KEYCODES.items()}
        self._names[SHIFT] = "SHIFT"
        self._names[CTRL] = "CTRL"

    def down(self, code):
        self.out.write(f"+{self._names.get(code, code)} ")

    def up(self, code):
        self.out.write(f"-{self._names.get(code, code)} ")
        self.out.flush()


# --------------------------------------------------------------------------- Linux
class UinputKeyboard(Keyboard):
    # ioctl numbers from <linux/uinput.h>
    UI_DEV_CREATE = 0x5501
    UI_DEV_DESTROY = 0x5502
    UI_SET_EVBIT = 0x40045564
    UI_SET_KEYBIT = 0x40045565
    EV_SYN, EV_KEY = 0x00, 0x01
    SYN_REPORT = 0
    BUS_USB = 0x03

    def __init__(self, name: str = "autopiano-virtual-keyboard"):
        import fcntl
        self._fcntl = fcntl
        try:
            self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        except PermissionError:
            raise PermissionError(
                "No permission to write /dev/uinput. Fix with:\n"
                "  sudo setfacl -m u:$USER:rw /dev/uinput        (until reboot)\n"
                "or add a udev rule, e.g. /etc/udev/rules.d/99-uinput.rules:\n"
                '  KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"\n'
                "and add yourself to the 'input' group."
            ) from None
        except FileNotFoundError:
            raise RuntimeError("/dev/uinput not found; try: sudo modprobe uinput") from None

        fcntl.ioctl(self.fd, self.UI_SET_EVBIT, self.EV_KEY)
        fcntl.ioctl(self.fd, self.UI_SET_EVBIT, self.EV_SYN)
        for code in set(KEYCODES.values()) | {SHIFT, CTRL}:
            fcntl.ioctl(self.fd, self.UI_SET_KEYBIT, code)

        # struct uinput_user_dev (legacy setup API, supported by every kernel)
        dev = struct.pack("80sHHHHi", name.encode()[:79], self.BUS_USB, 0x1234, 0x5678, 1, 0)
        dev += b"\0" * (4 * 64 * 4)  # absmax/absmin/absfuzz/absflat
        os.write(self.fd, dev)
        fcntl.ioctl(self.fd, self.UI_DEV_CREATE)
        # Give the compositor / libinput a moment to pick up the new device.
        time.sleep(1.0)

    def _emit(self, etype, code, value):
        now = time.time()
        sec = int(now)
        usec = int((now - sec) * 1e6)
        os.write(self.fd, struct.pack("llHHi", sec, usec, etype, code, value))

    def _key(self, code, value):
        self._emit(self.EV_KEY, code, value)
        self._emit(self.EV_SYN, self.SYN_REPORT, 0)

    def down(self, code):
        self._key(code, 1)

    def up(self, code):
        self._key(code, 0)

    def close(self):
        if getattr(self, "fd", None) is not None:
            try:
                for code in (SHIFT, CTRL):
                    self.up(code)
                self._fcntl.ioctl(self.fd, self.UI_DEV_DESTROY)
            finally:
                os.close(self.fd)
                self.fd = None


# ------------------------------------------------------------------------- Windows
class WindowsKeyboard(Keyboard):
    def __init__(self):
        import ctypes
        from ctypes import wintypes

        ULONG_PTR = ctypes.c_size_t

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ULONG_PTR)]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                        ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD),
                        ("wParamH", wintypes.WORD)]

        class _U(ctypes.Union):
            _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]

        class INPUT(ctypes.Structure):
            _anonymous_ = ("u",)
            _fields_ = [("type", wintypes.DWORD), ("u", _U)]

        self._INPUT = INPUT
        self._KEYBDINPUT = KEYBDINPUT
        self._send = ctypes.windll.user32.SendInput
        self._ctypes = ctypes
        try:  # sharper sleep() resolution
            ctypes.windll.winmm.timeBeginPeriod(1)
        except Exception:
            pass

    def _send_scan(self, code, up):
        KEYEVENTF_SCANCODE, KEYEVENTF_KEYUP = 0x0008, 0x0002
        flags = KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0)
        inp = self._INPUT(type=1, ki=self._KEYBDINPUT(0, code, flags, 0, 0))
        self._send(1, self._ctypes.byref(inp), self._ctypes.sizeof(inp))

    def down(self, code):
        self._send_scan(code, False)

    def up(self, code):
        self._send_scan(code, True)

    def close(self):
        for code in (SHIFT, CTRL):
            self.up(code)
        try:
            self._ctypes.windll.winmm.timeEndPeriod(1)
        except Exception:
            pass


def open_keyboard(dry_run: bool = False) -> Keyboard:
    if dry_run:
        return DryRunKeyboard()
    if sys.platform.startswith("linux"):
        return UinputKeyboard()
    if sys.platform == "win32":
        return WindowsKeyboard()
    raise RuntimeError(f"Unsupported platform {sys.platform!r} (use --dry-run to test)")
