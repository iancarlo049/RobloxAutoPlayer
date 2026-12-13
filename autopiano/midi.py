"""Minimal, dependency-free Standard MIDI File (.mid) parser.

Only what an auto-player needs: note on/off events with absolute times in
seconds (tempo map applied), plus per-track metadata.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field


class MidiError(Exception):
    pass


@dataclass
class Note:
    time: float      # seconds from song start
    pitch: int       # MIDI note number 0-127
    velocity: int
    channel: int     # 0-15 (9 = General MIDI drums)
    track: int


@dataclass
class TrackInfo:
    index: int
    name: str = ""
    channels: set = field(default_factory=set)
    note_count: int = 0
    lowest: int = 127
    highest: int = 0


@dataclass
class MidiFile:
    notes: list          # list[Note], sorted by time
    tracks: list         # list[TrackInfo]
    duration: float      # seconds


def _read_varlen(data: bytes, pos: int) -> tuple[int, int]:
    value = 0
    for _ in range(4):
        if pos >= len(data):
            raise MidiError("truncated variable-length value")
        b = data[pos]
        pos += 1
        value = (value << 7) | (b & 0x7F)
        if not b & 0x80:
            return value, pos
    raise MidiError("variable-length value too long")


def _parse_track(data: bytes, track_index: int):
    """Yield (tick, kind, payload) for the events we care about."""
    pos = 0
    tick = 0
    running = None
    events = []
    name = ""
    while pos < len(data):
        delta, pos = _read_varlen(data, pos)
        tick += delta
        if pos >= len(data):
            break
        status = data[pos]
        if status & 0x80:
            pos += 1
        else:
            if running is None:
                raise MidiError(f"track {track_index}: data byte without status")
            status = running

        if status == 0xFF:  # meta event
            mtype = data[pos]
            length, pos = _read_varlen(data, pos + 1)
            payload = data[pos:pos + length]
            pos += length
            if mtype == 0x51 and length == 3:
                events.append((tick, "tempo", int.from_bytes(payload, "big")))
            elif mtype == 0x03 and not name:
                name = payload.decode("latin-1", "replace").strip()
            elif mtype == 0x2F:
                break
            running = None
        elif status in (0xF0, 0xF7):  # sysex
            length, pos = _read_varlen(data, pos)
            pos += length
            running = None
        elif 0xF1 <= status <= 0xFE:  # system common / realtime (rare in files)
            pos += {0xF1: 1, 0xF2: 2, 0xF3: 1}.get(status, 0)
        else:
            running = status
            kind = status & 0xF0
            channel = status & 0x0F
            nbytes = 1 if kind in (0xC0, 0xD0) else 2
            args = data[pos:pos + nbytes]
            pos += nbytes
            if len(args) < nbytes:
                break
            if kind == 0x90 and args[1] > 0:
                events.append((tick, "on", (channel, args[0], args[1])))
            elif kind == 0x80 or (kind == 0x90 and args[1] == 0):
                events.append((tick, "off", (channel, args[0])))
    return events, name


def load(path: str) -> MidiFile:
    with open(path, "rb") as f:
        data = f.read()

    # Some files carry a RIFF ("RMID") wrapper.
    if data[:4] == b"RIFF":
        idx = data.find(b"MThd")
        if idx < 0:
            raise MidiError("RIFF file without MIDI data")
        data = data[idx:]

    if data[:4] != b"MThd":
        raise MidiError("not a MIDI file (missing MThd header)")
    hlen = struct.unpack(">I", data[4:8])[0]
    fmt, ntracks, division = struct.unpack(">HHH", data[8:14])
    pos = 8 + hlen

    if division & 0x8000:  # SMPTE timing: fixed ticks per second
        fps = 256 - (division >> 8)
        fps = 29.97 if fps == 29 else fps
        ticks_per_sec = fps * (division & 0xFF)
        tpq = None
    else:
        tpq = division
        ticks_per_sec = None

    raw_tracks = []
    while pos + 8 <= len(data) and len(raw_tracks) < ntracks:
        cid = data[pos:pos + 4]
        clen = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        chunk = data[pos + 8:pos + 8 + clen]
        pos += 8 + clen
        if cid == b"MTrk":
            raw_tracks.append(chunk)

    parsed = [_parse_track(t, i) for i, t in enumerate(raw_tracks)]

    # Global tempo map (format 0/1 share one; format 2 is treated the same way).
    tempos = sorted((tick, val) for evs, _ in parsed for tick, k, val in evs if k == "tempo")

    def tick_to_sec_factory():
        if ticks_per_sec:
            return lambda tick: tick / ticks_per_sec
        # Precompute segment starts: (tick, seconds_at_tick, us_per_quarter)
        segs = [(0, 0.0, 500000)]
        for tick, us in tempos:
            t0, s0, us0 = segs[-1]
            s = s0 + (tick - t0) * us0 / 1e6 / tpq
            if tick == t0:
                segs[-1] = (t0, s0, us)
            else:
                segs.append((tick, s, us))
        starts = [s[0] for s in segs]

        import bisect

        def conv(tick):
            i = bisect.bisect_right(starts, tick) - 1
            t0, s0, us = segs[i]
            return s0 + (tick - t0) * us / 1e6 / tpq
        return conv

    to_sec = tick_to_sec_factory()

    notes = []
    infos = []
    duration = 0.0
    for ti, (evs, name) in enumerate(parsed):
        info = TrackInfo(index=ti, name=name)
        for tick, kind, val in evs:
            if kind == "on":
                ch, pitch, vel = val
                t = to_sec(tick)
                notes.append(Note(t, pitch, vel, ch, ti))
                info.channels.add(ch)
                info.note_count += 1
                info.lowest = min(info.lowest, pitch)
                info.highest = max(info.highest, pitch)
                duration = max(duration, t)
            elif kind == "off":
                duration = max(duration, to_sec(tick))
        infos.append(info)

    notes.sort(key=lambda n: (n.time, n.pitch))
    return MidiFile(notes=notes, tracks=infos, duration=duration)
