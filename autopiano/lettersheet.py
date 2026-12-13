"""Reader for Roblox / Virtual Piano letter sheets (plain text).

Notation (rhythm in these sheets is only approximate):

    t y u        notes separated by spaces: one step apart
    tyu          notes written together: half a step apart (quick)
    [tuo]        chord: pressed together
    [t u o]      chord with spaces: fast roll, an 1/8 step apart
    |            rest: adds 2 steps
    -            rest: adds 1 step
    # comment    lines starting with '#' or '//' are ignored

The length of one step is set by SongOptions.sheet_step (seconds).
"""
from __future__ import annotations

from .keymap import LAYOUT_61, LOW_61
from .midi import MidiFile, Note, TrackInfo

CHAR_TO_PITCH = {ch: LOW_61 + i for i, ch in enumerate(LAYOUT_61)}

ADJACENT, SPACED, ROLL = 0.5, 1.0, 0.125


def parse(text: str, step: float = 0.25, name: str = "sheet") -> MidiFile:
    lines = [ln for ln in text.splitlines()
             if not ln.lstrip().startswith(("#", "//"))]
    src = "\n".join(lines)

    notes: list[Note] = []
    t = None          # time (in steps) of the last note/chord
    gap = ADJACENT    # distance from the last note to the next one

    def place(pitch_times):
        nonlocal t, gap
        t = 0.0 if t is None else t + gap
        for pitch, offset in pitch_times:
            notes.append(Note((t + offset) * step, pitch, 80, 0, 0))
        gap = ADJACENT

    i = 0
    while i < len(src):
        ch = src[i]
        if ch == "[":
            end = src.find("]", i + 1)
            if end < 0:
                end = len(src)
            inner = src[i + 1:end]
            pitches = [CHAR_TO_PITCH[c] for c in inner if c in CHAR_TO_PITCH]
            if pitches:
                roll = any(c.isspace() for c in inner.strip())
                place([(p, k * ROLL if roll else 0.0) for k, p in enumerate(pitches)])
            i = end + 1
            continue
        if ch in CHAR_TO_PITCH:
            place([(CHAR_TO_PITCH[ch], 0.0)])
        elif ch.isspace():
            gap = max(gap, SPACED)
        elif ch == "|":
            gap = max(gap, SPACED) + 2
        elif ch == "-":
            gap = max(gap, SPACED) + 1
        i += 1

    notes.sort(key=lambda n: (n.time, n.pitch))
    info = TrackInfo(index=0, name=name, channels={0}, note_count=len(notes))
    if notes:
        info.lowest = min(n.pitch for n in notes)
        info.highest = max(n.pitch for n in notes)
    return MidiFile(notes=notes, tracks=[info],
                    duration=notes[-1].time if notes else 0.0)
