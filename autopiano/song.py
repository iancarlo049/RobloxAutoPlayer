"""Turn a parsed MIDI file into a schedule of key chords."""
from __future__ import annotations

from dataclasses import dataclass

from . import loaders, midi
from .keymap import KeyMap, Key


@dataclass
class Chord:
    time: float          # seconds (before speed scaling)
    keys: list           # list[Key], de-duplicated


@dataclass
class SongOptions:
    transpose: int | None = None   # semitones; None = automatic octave shift
    full88: bool = False
    include_drums: bool = False
    tracks: set | None = None      # track indices to play; None = all
    chord_window: float = 0.012    # notes closer than this are pressed together
    max_chord: int = 0             # 0 = unlimited; else press at most N keys per chord
    sheet_step: float = 0.25       # seconds per step in letter sheets (.txt)


@dataclass
class Song:
    name: str
    chords: list         # list[Chord]
    duration: float
    transpose: int
    folded: int          # notes moved by octave to fit the keyboard
    source: midi.MidiFile


def build(path: str, opts: SongOptions, log=print) -> Song:
    mf = loaders.load(path, opts.sheet_step, log)
    km = KeyMap(full88=opts.full88)

    notes = [n for n in mf.notes
             if (opts.include_drums or n.channel != 9)
             and (opts.tracks is None or n.track in opts.tracks)]

    transpose = opts.transpose
    if transpose is None:
        transpose = km.best_octave_shift(n.pitch for n in notes)

    folded = km.out_of_range(n.pitch + transpose for n in notes)

    chords: list[Chord] = []
    for n in notes:
        key = km.key(n.pitch + transpose)
        if chords and n.time - chords[-1].time <= opts.chord_window:
            if key not in chords[-1].keys:
                chords[-1].keys.append(key)
        else:
            chords.append(Chord(n.time, [key]))

    if opts.max_chord > 0:
        for c in chords:
            if len(c.keys) > opts.max_chord:
                c.keys = c.keys[:opts.max_chord]

    # Start playback at the first note rather than at MIDI time zero.
    offset = chords[0].time if chords else 0.0
    for c in chords:
        c.time -= offset

    import os
    return Song(
        name=os.path.splitext(os.path.basename(path))[0],
        chords=chords,
        duration=(chords[-1].time if chords else 0.0),
        transpose=transpose,
        folded=folded,
        source=mf,
    )


def to_sheet(song: Song, line_width: int = 80) -> str:
    """Render as a virtual-piano style text sheet: chords in [brackets]."""
    out, line = [], ""
    for c in song.chords:
        tok = c.keys[0].label() if len(c.keys) == 1 else "[" + "".join(k.label() for k in c.keys) + "]"
        if len(line) + len(tok) + 1 > line_width:
            out.append(line.rstrip())
            line = ""
        line += tok + " "
    if line:
        out.append(line.rstrip())
    return "\n".join(out)
