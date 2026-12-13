"""Playback engine: presses chords at the right time, with pause/stop."""
from __future__ import annotations

import threading
import time

from .keyboard import Keyboard
from .keymap import SHIFT, CTRL
from .song import Song


class Player:
    def __init__(self, kb: Keyboard, key_gap: float = 0.001, hold: float = 0.0):
        self.kb = kb
        self.key_gap = key_gap   # pause between individual key events
        self.hold = hold         # how long plain keys stay held
        self.speed = 1.0
        self._stop = threading.Event()
        self._paused = threading.Event()
        self.position = 0.0      # seconds into the song (song time)
        self.index = 0
        self.on_progress = None  # callback(position, duration)
        self.on_chord = None     # callback(keys) after each chord is pressed

    # -- control (thread-safe) -------------------------------------------------
    def stop(self):
        self._stop.set()
        self._paused.clear()

    def pause(self):
        self._paused.set()

    def resume(self):
        self._paused.clear()

    @property
    def paused(self):
        return self._paused.is_set()

    # -- key output ------------------------------------------------------------
    def _gap(self):
        if self.key_gap > 0:
            time.sleep(self.key_gap)

    def press_chord(self, keys):
        plain = [k for k in keys if k.modifier == 0]
        shifted = [k for k in keys if k.modifier == SHIFT]
        ctrl = [k for k in keys if k.modifier == CTRL]

        # Plain keys together, then release before any modifier goes down so a
        # held Shift can't turn a white key into a black one.
        for k in plain:
            self.kb.down(k.code)
        if self.hold > 0:
            time.sleep(self.hold)
        for k in plain:
            self.kb.up(k.code)
        if plain and (shifted or ctrl):
            self._gap()

        for mod, group in ((SHIFT, shifted), (CTRL, ctrl)):
            if not group:
                continue
            self.kb.down(mod)
            self._gap()
            for k in group:
                self.kb.down(k.code)
                self.kb.up(k.code)
                self._gap()
            self.kb.up(mod)
            self._gap()

    # -- main loop -------------------------------------------------------------
    def play(self, song: Song, start_index: int = 0) -> bool:
        """Blocking. Returns True if the song finished, False if stopped."""
        self._stop.clear()
        chords = song.chords
        self.index = start_index
        song_t0 = chords[start_index].time if chords and start_index < len(chords) else 0.0
        wall_t0 = time.perf_counter()
        speed = self.speed

        while self.index < len(chords):
            if self.speed != speed:  # re-anchor so a speed change doesn't jump
                now = time.perf_counter()
                song_t0 += (now - wall_t0) * speed
                wall_t0 = now
                speed = self.speed
            if self._stop.is_set():
                return False
            if self._paused.is_set():
                paused_at = time.perf_counter()
                while self._paused.is_set() and not self._stop.is_set():
                    time.sleep(0.02)
                wall_t0 += time.perf_counter() - paused_at
                continue

            chord = chords[self.index]
            target = wall_t0 + (chord.time - song_t0) / speed
            now = time.perf_counter()
            wait = target - now
            if wait > 0.003:
                # Sleep in small slices so stop/pause stay responsive.
                time.sleep(min(wait - 0.002, 0.05))
                continue
            while time.perf_counter() < target:
                pass  # spin for the last couple of ms for tight timing

            self.press_chord(chord.keys)
            if self.on_chord:
                self.on_chord(chord.keys)
            self.position = chord.time
            self.index += 1
            if self.on_progress:
                self.on_progress(self.position, song.duration)
        return True

    def set_speed(self, speed: float):
        """Change speed mid-song without jumping."""
        self.speed = max(0.05, speed)
