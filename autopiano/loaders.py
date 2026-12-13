"""Load any supported file into a MidiFile (notes with times in seconds)."""
from __future__ import annotations

import os

from . import convert, lettersheet, midi, musicxml
from .midi import MidiError, MidiFile

MIDI_EXT = (".mid", ".midi", ".kar", ".rmi")
XML_EXT = (".musicxml", ".mxl", ".xml")
SHEET_EXT = (".txt",)
MUSESCORE_EXT = (".mscz", ".mscx")
OMR_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff")
SUPPORTED = MIDI_EXT + XML_EXT + SHEET_EXT + MUSESCORE_EXT + OMR_EXT

FILE_TYPES = [
    ("All supported", " ".join("*" + e for e in SUPPORTED)),
    ("MIDI", " ".join("*" + e for e in MIDI_EXT)),
    ("MusicXML", " ".join("*" + e for e in XML_EXT)),
    ("Letter sheet", "*.txt"),
    ("MuseScore", " ".join("*" + e for e in MUSESCORE_EXT)),
    ("PDF / image score", " ".join("*" + e for e in OMR_EXT)),
    ("All files", "*"),
]


def _concat(files: list[MidiFile], gap: float = 1.0) -> MidiFile:
    if len(files) == 1:
        return files[0]
    notes, offset = [], 0.0
    for f in files:
        for n in f.notes:
            n.time += offset
            notes.append(n)
        offset += f.duration + gap
    return MidiFile(notes=notes, tracks=files[0].tracks, duration=offset - gap)


def load(path: str, sheet_step: float = 0.25, log=print) -> MidiFile:
    ext = os.path.splitext(path)[1].lower()
    if ext in MIDI_EXT:
        return midi.load(path)
    if ext in XML_EXT:
        return musicxml.load(path)
    if ext in SHEET_EXT:
        with open(path, encoding="utf-8", errors="replace") as f:
            return lettersheet.parse(f.read(), sheet_step,
                                     name=os.path.splitext(os.path.basename(path))[0])
    if ext in MUSESCORE_EXT:
        return midi.load(convert.musescore_to_midi(path))
    if ext in OMR_EXT:
        return _concat([musicxml.load(p) for p in convert.audiveris_to_mxl(path, log)])

    # Unknown extension: sniff the content.
    with open(path, "rb") as f:
        head = f.read(512)
    if head.startswith((b"MThd", b"RIFF")):
        return midi.load(path)
    if b"score-partwise" in head or head.startswith(b"PK"):
        return musicxml.load(path)
    raise MidiError(f"don't know how to read {os.path.basename(path)!r}")
