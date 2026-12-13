"""Global hotkeys that work while Roblox has focus.

* Linux: reads physical keyboards from /dev/input (needs the 'input' group;
  this works on Wayland, where normal hotkey libraries can't see other apps).
* Windows: polls GetAsyncKeyState.

If hotkeys can't be enabled, start() returns a reason string and the caller
falls back to the GUI buttons / Ctrl+C.
"""
from __future__ import annotations

import glob
import os
import select
import struct
import sys
import threading
import time

from .keymap import KEYCODES

# Linux keycode -> Windows virtual-key code, for the F-keys.
_VK = {KEYCODES[f"f{i}"]: 0x70 + i - 1 for i in range(1, 13)}


class Hotkeys:
    def __init__(self, bindings: dict):
        """bindings: {"f6": callback, ...}"""
        self.bindings = {KEYCODES[k.lower()]: cb for k, cb in bindings.items()}
        self._stop = threading.Event()
        self._thread = None

    def start(self) -> str | None:
        if sys.platform.startswith("linux"):
            return self._start_linux()
        if sys.platform == "win32":
            self._thread = threading.Thread(target=self._run_windows, daemon=True)
            self._thread.start()
            return None
        return "hotkeys not supported on this platform"

    def stop(self):
        self._stop.set()

    # -- Linux -----------------------------------------------------------------
    def _start_linux(self):
        paths = sorted(set(os.path.realpath(p) for p in
                           glob.glob("/dev/input/by-id/*-event-kbd") +
                           glob.glob("/dev/input/by-path/*-event-kbd")))
        fds, denied = [], False
        for p in paths:
            try:
                fds.append(os.open(p, os.O_RDONLY | os.O_NONBLOCK))
            except PermissionError:
                denied = True
            except OSError:
                pass
        if not fds:
            if denied:
                return ("no permission to read /dev/input (global hotkeys off). "
                        "Enable with: sudo usermod -aG input $USER, then log out and back in")
            return "no keyboard found under /dev/input (global hotkeys off)"
        self._thread = threading.Thread(target=self._run_linux, args=(fds,), daemon=True)
        self._thread.start()
        return None

    def _run_linux(self, fds):
        fmt = "llHHi"
        size = struct.calcsize(fmt)
        try:
            while not self._stop.is_set():
                ready, _, _ = select.select(fds, [], [], 0.2)
                for fd in ready:
                    try:
                        data = os.read(fd, size * 64)
                    except BlockingIOError:
                        continue
                    except OSError:  # device unplugged
                        fds.remove(fd)
                        continue
                    for off in range(0, len(data) - size + 1, size):
                        _, _, etype, code, value = struct.unpack_from(fmt, data, off)
                        if etype == 1 and value == 1 and code in self.bindings:
                            self._fire(code)
        finally:
            for fd in fds:
                os.close(fd)

    # -- Windows ---------------------------------------------------------------
    def _run_windows(self):
        import ctypes
        get = ctypes.windll.user32.GetAsyncKeyState
        was_down = {}
        while not self._stop.is_set():
            for code in self.bindings:
                down = bool(get(_VK.get(code, 0)) & 0x8000)
                if down and not was_down.get(code):
                    self._fire(code)
                was_down[code] = down
            time.sleep(0.02)

    def _fire(self, code):
        try:
            self.bindings[code]()
        except Exception as e:  # never kill the listener thread
            print(f"[hotkey] error: {e}", file=sys.stderr)
