"""On-screen 61-key piano that lights up keys as they are played."""
from __future__ import annotations

import tkinter as tk

from .keymap import LAYOUT_61

BLACK_PCS = {1, 3, 6, 8, 10}


class PianoView(tk.Canvas):
    WHITE_W, WHITE_H = 22, 110
    BLACK_W, BLACK_H = 14, 68
    FLASH_MS = 160

    def __init__(self, master, **kw):
        whites = sum(1 for i in range(61) if i % 12 not in BLACK_PCS)
        width = whites * self.WHITE_W + 1
        super().__init__(master, width=width, height=self.WHITE_H + 1,
                         bg="#222", highlightthickness=0, **kw)
        self.items: dict[str, int] = {}     # key char -> rectangle id
        self.colors: dict[str, str] = {}
        self.jobs: dict[str, str] = {}

        # Whites first, so the blacks are drawn on top of them.
        x = 0
        white_x = {}
        for i, ch in enumerate(LAYOUT_61):
            if i % 12 in BLACK_PCS:
                continue
            white_x[i] = x
            r = self.create_rectangle(x, 0, x + self.WHITE_W, self.WHITE_H,
                                      fill="white", outline="#444")
            self.create_text(x + self.WHITE_W / 2, self.WHITE_H - 10, text=ch,
                             fill="#888", font=("TkDefaultFont", 9))
            self.items[ch], self.colors[ch] = r, "white"
            x += self.WHITE_W

        for i, ch in enumerate(LAYOUT_61):
            if i % 12 not in BLACK_PCS:
                continue
            # Centered on the boundary after the white key to its left.
            cx = white_x[i - 1] + self.WHITE_W
            r = self.create_rectangle(cx - self.BLACK_W / 2, 0, cx + self.BLACK_W / 2, self.BLACK_H,
                                      fill="black", outline="#000")
            self.create_text(cx, self.BLACK_H - 9, text=ch, fill="white",
                             font=("TkDefaultFont", 8))
            self.items[ch], self.colors[ch] = r, "black"

    def flash(self, chars):
        for ch in chars:
            item = self.items.get(ch)
            if item is None:
                continue
            self.itemconfig(item, fill="#4da3ff" if self.colors[ch] == "white" else "#1f6fd1")
            if ch in self.jobs:
                self.after_cancel(self.jobs[ch])
            self.jobs[ch] = self.after(self.FLASH_MS, self._unflash, ch)

    def _unflash(self, ch):
        self.jobs.pop(ch, None)
        self.itemconfig(self.items[ch], fill=self.colors[ch])

    def clear(self):
        for ch in list(self.jobs):
            self.after_cancel(self.jobs.pop(ch))
            self.itemconfig(self.items[ch], fill=self.colors[ch])
