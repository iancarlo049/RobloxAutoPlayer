"""Save a MidiFile (e.g. from MusicXML / OMR / a letter sheet) as a .mid file,
handy for listening to the result in any player before using it in-game."""
from __future__ import annotations

import struct

from .midi import MidiFile

TPQ = 480
TEMPO_US = 500000  # 120 bpm -> 960 ticks per second
NOTE_LEN = 0.25    # seconds; only onsets are stored, so give each note a short length


def _varlen(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def save(mf: MidiFile, path: str):
    ticks_per_sec = TPQ * 1e6 / TEMPO_US
    events = []
    for n in mf.notes:
        ch = n.channel & 0x0F
        on = round(n.time * ticks_per_sec)
        events.append((on, 1, bytes([0x90 | ch, n.pitch, max(1, n.velocity)])))
        events.append((on + round(NOTE_LEN * ticks_per_sec), 0, bytes([0x80 | ch, n.pitch, 0])))
    events.sort(key=lambda e: (e[0], e[1]))
    body = b"\x00\xff\x51\x03" + TEMPO_US.to_bytes(3, "big")
    last = 0
    for tick, _, ev in events:
        body += _varlen(tick - last) + ev
        last = tick
    body += b"\x00\xff\x2f\x00"
    with open(path, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, TPQ))
        f.write(b"MTrk" + struct.pack(">I", len(body)) + body)
