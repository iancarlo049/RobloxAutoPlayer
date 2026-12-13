"""Run with:  python3 -m unittest discover tests"""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autopiano import midi, song  # noqa: E402
from autopiano.keymap import KeyMap, SHIFT, CTRL, KEYCODES, LAYOUT_61  # noqa: E402
from autopiano.player import Player  # noqa: E402


def varlen(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    return bytes(reversed(out))


def make_midi(tracks, tpq=480, fmt=1):
    """tracks: list of list[(delta_ticks, raw_event_bytes)]"""
    data = b"MThd" + struct.pack(">IHHH", 6, fmt, len(tracks), tpq)
    for evs in tracks:
        body = b"".join(varlen(d) + e for d, e in evs) + b"\x00\xff\x2f\x00"
        data += b"MTrk" + struct.pack(">I", len(body)) + body
    return data


class MidiTests(unittest.TestCase):
    def write(self, data):
        f = tempfile.NamedTemporaryFile(suffix=".mid", delete=False)
        f.write(data)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_tempo_map_running_status_and_tracks(self):
        tempo_track = [
            (0, b"\xff\x51\x03" + (500000).to_bytes(3, "big")),   # 120 bpm
            (960, b"\xff\x51\x03" + (1000000).to_bytes(3, "big")),  # 60 bpm after 2 beats
        ]
        notes = [
            (0, b"\xff\x03\x05Piano"),
            (0, b"\x90\x3c\x64"),      # C4 on @ 0s
            (480, b"\x3c\x00"),        # running status, vel 0 = off
            (0, b"\x40\x64"),          # E4 on @ 0.5s (running status)
            (960, b"\x80\x40\x00"),    # off @ tick 1440
            (0, b"\x90\x43\x64"),      # G4 on @ tick 1440
        ]
        drums = [(480, b"\x99\x24\x64")]
        mf = midi.load(self.write(make_midi([tempo_track, notes, drums])))
        times = [(round(n.time, 4), n.pitch, n.channel) for n in mf.notes]
        # tick 1440 = 960 ticks @120bpm (1.0s) + 480 ticks @60bpm (1.0s) = 2.0s
        self.assertEqual(times, [(0.0, 60, 0), (0.5, 36, 9), (0.5, 64, 0), (2.0, 67, 0)])
        self.assertEqual(mf.tracks[1].name, "Piano")

    def test_song_build_skips_drums_and_groups_chords(self):
        trk = [(0, b"\x90\x3c\x64"), (0, b"\x90\x40\x64"), (0, b"\x90\x43\x64"),
               (480, b"\x99\x24\x64"), (0, b"\x90\x3d\x64")]
        s = song.build(self.write(make_midi([trk], fmt=0)), song.SongOptions())
        self.assertEqual(len(s.chords), 2)
        self.assertEqual([k.char for k in s.chords[0].keys], ["t", "u", "o"])  # C4 E4 G4
        self.assertEqual([k.char for k in s.chords[1].keys], ["T"])            # C#4


class KeymapTests(unittest.TestCase):
    def test_layout(self):
        km = KeyMap()
        self.assertEqual(len(LAYOUT_61), 61)
        self.assertEqual(km.key(36).char, "1")       # C2
        self.assertEqual(km.key(60).char, "t")       # middle C
        self.assertEqual(km.key(96).char, "m")       # C7
        self.assertEqual(km.key(37), km.map[37])
        self.assertEqual(km.key(37).modifier, SHIFT)  # C#2 = '!'
        self.assertEqual(km.key(37).code, KEYCODES["1"])
        self.assertEqual(km.key(61).char, "T")

    def test_black_keys_are_shifted(self):
        km = KeyMap()
        for p in range(36, 97):
            black = p % 12 in (1, 3, 6, 8, 10)
            self.assertEqual(km.key(p).modifier == SHIFT, black, p)

    def test_folding_and_88(self):
        km = KeyMap()
        self.assertEqual(km.key(24).char, "1")   # C1 folds to C2
        self.assertEqual(km.key(108).char, "m")  # C8 folds to C7
        k88 = KeyMap(full88=True)
        self.assertEqual(k88.key(21), k88.map[21])
        self.assertEqual(k88.key(21).modifier, CTRL)
        self.assertEqual(k88.key(108).char, "j")
        self.assertEqual(KeyMap().best_octave_shift([12, 14, 16]), 24)


class LayoutTableTests(unittest.TestCase):
    """The 61-key Virtual Piano layout, octave by octave (C .. B)."""
    TABLE = {
        2: "1 ! 2 @ 3 4 $ 5 % 6 ^ 7",
        3: "8 * 9 ( 0 q Q w W e E r",
        4: "t T y Y u i I o O p P a",
        5: "s S d D f g G h H j J k",
        6: "l L z Z x c C v V b B n",
    }

    def test_matches_table(self):
        km = KeyMap()
        for octave, row in self.TABLE.items():
            for pc, ch in enumerate(row.split()):
                pitch = (octave + 1) * 12 + pc
                self.assertEqual(km.key(pitch).char, ch, (octave, pc))
        self.assertEqual(km.key(96).char, "m")  # C7

    def test_key_orders(self):
        whites = "".join(c for i, c in enumerate(LAYOUT_61) if i % 12 not in (1, 3, 6, 8, 10))
        blacks = "".join(c for i, c in enumerate(LAYOUT_61) if i % 12 in (1, 3, 6, 8, 10))
        self.assertEqual(whites, "1234567890qwertyuiopasdfghjklzxcvbnm")
        self.assertEqual(blacks, "!@$%^*(QWETYIOPSDGHJLZCVB")

    def test_black_key_is_shift_of_white_to_its_left(self):
        km = KeyMap()
        for p in range(37, 97):
            if p % 12 in (1, 3, 6, 8, 10):
                self.assertEqual(km.key(p).code, km.key(p - 1).code, p)
                self.assertEqual(km.key(p).modifier, SHIFT)


class PlayerTests(unittest.TestCase):
    def test_modifier_ordering(self):
        log = []

        class FakeKB:
            def down(self, c): log.append(("d", c))
            def up(self, c): log.append(("u", c))

        km = KeyMap()
        Player(FakeKB(), key_gap=0).press_chord([km.key(60), km.key(61), km.key(64)])
        t, e = KEYCODES["t"], KEYCODES["u"]
        self.assertEqual(log, [("d", t), ("d", e), ("u", t), ("u", e),
                               ("d", SHIFT), ("d", t), ("u", t), ("u", SHIFT)])


if __name__ == "__main__":
    unittest.main()
