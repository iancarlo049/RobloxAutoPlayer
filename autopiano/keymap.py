"""MIDI note -> keyboard key mapping for Roblox-style virtual pianos.

Jujutsu Shenanigans' piano uses the standard Roblox "virtual piano" layout:
61 keys from C2 (MIDI 36) to C7 (MIDI 96). White keys are plain keys, black
keys are Shift + key (uppercase letters / number-row symbols).

Many Roblox pianos also offer an 88-key mode, where the extra low notes
(A0-B1) and high notes (C#7-C8) are played with Ctrl + key. That is optional
here (``--full88``) because not every piano supports it; by default notes
outside the 61-key range are folded back in by octaves.
"""
from __future__ import annotations

from dataclasses import dataclass

# Linux input-event keycodes. For these keys they're identical to PC set-1
# scancodes, so the same numbers work for the Windows SendInput backend.
KEYCODES = {
    "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11,
    "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24, "p": 25,
    "a": 30, "s": 31, "d": 32, "f": 33, "g": 34, "h": 35, "j": 36, "k": 37, "l": 38,
    "z": 44, "x": 45, "c": 46, "v": 47, "b": 48, "n": 49, "m": 50,
    "space": 57, "esc": 1,
    "f1": 59, "f2": 60, "f3": 61, "f4": 62, "f5": 63, "f6": 64,
    "f7": 65, "f8": 66, "f9": 67, "f10": 68, "f11": 87, "f12": 88,
}
SHIFT = 42
CTRL = 29

# Number-row symbols -> the digit key they live on (US layout).
SHIFTED_SYMBOLS = {"!": "1", "@": "2", "#": "3", "$": "4", "%": "5",
                   "^": "6", "&": "7", "*": "8", "(": "9", ")": "0"}

# The classic 61-key Roblox / virtualpiano.net layout, C2 .. C7.
LAYOUT_61 = "1!2@34$5%6^78*9(0qQwWeErtTyYuiIoOpPasSdDfgGhHjJklLzZxcCvVbBnm"
LOW_61 = 36   # C2
assert len(LAYOUT_61) == 61

# 88-key extension (Ctrl + key): A0..B1 below, C#7..C8 above.
LOW_EXT = "1234567890qwert"       # MIDI 21..35
HIGH_EXT = "yuiopasdfghj"         # MIDI 97..108


@dataclass(frozen=True)
class Key:
    char: str        # the key as shown in sheets, e.g. "Q" or "$"
    code: int        # keycode to press
    modifier: int    # 0, SHIFT or CTRL

    def label(self) -> str:
        return ("^" + self.char) if self.modifier == CTRL else self.char


def _key_for_char(ch: str) -> Key:
    if ch in SHIFTED_SYMBOLS:
        return Key(ch, KEYCODES[SHIFTED_SYMBOLS[ch]], SHIFT)
    if ch.isalpha() and ch.isupper():
        return Key(ch, KEYCODES[ch.lower()], SHIFT)
    return Key(ch, KEYCODES[ch], 0)


class KeyMap:
    def __init__(self, full88: bool = False):
        self.full88 = full88
        self.map: dict[int, Key] = {}
        for i, ch in enumerate(LAYOUT_61):
            self.map[LOW_61 + i] = _key_for_char(ch)
        if full88:
            for i, ch in enumerate(LOW_EXT):
                self.map[21 + i] = Key(ch, KEYCODES[ch], CTRL)
            for i, ch in enumerate(HIGH_EXT):
                self.map[97 + i] = Key(ch, KEYCODES[ch], CTRL)
        self.low = min(self.map)
        self.high = max(self.map)

    def fold(self, pitch: int) -> int:
        """Move a pitch by whole octaves until it's playable."""
        while pitch < self.low:
            pitch += 12
        while pitch > self.high:
            pitch -= 12
        return pitch

    def key(self, pitch: int) -> Key:
        return self.map[self.fold(pitch)]

    def out_of_range(self, pitches) -> int:
        return sum(1 for p in pitches if p < self.low or p > self.high)

    def best_octave_shift(self, pitches) -> int:
        """Octave transposition (in semitones) that keeps the most notes in range."""
        pitches = list(pitches)
        if not pitches:
            return 0
        best = min(range(-48, 49, 12),
                   key=lambda s: (self.out_of_range(p + s for p in pitches), abs(s)))
        return best
