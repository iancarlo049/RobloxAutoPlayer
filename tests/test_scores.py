"""Tests for letter sheets, MusicXML and the loader."""
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autopiano import lettersheet, loaders, midi, musicxml, song  # noqa: E402
from autopiano.midi import MidiError  # noqa: E402
from autopiano.midiwrite import save  # noqa: E402


def times(mf, step=1.0):
    return [(round(n.time / step, 4), n.pitch) for n in mf.notes]


class LetterSheetTests(unittest.TestCase):
    def test_basic_rhythm(self):
        mf = lettersheet.parse("t y [tuo] uu | i", step=1.0)
        self.assertEqual(times(mf), [
            (0, 60), (1, 62), (2, 60), (2, 64), (2, 67),
            (3, 64), (3.5, 64), (6.5, 65)])

    def test_roll_comments_and_symbols(self):
        mf = lettersheet.parse("# title line with letters\n[t u o] $ - !", step=1.0)
        self.assertEqual(times(mf), [(0, 60), (0.125, 64), (0.25, 67), (1, 42), (3, 37)])

    def test_step_scaling(self):
        mf = lettersheet.parse("t y", step=0.3)
        self.assertAlmostEqual(mf.notes[1].time, 0.3)


def score(measures_xml, divisions=1, parts=None):
    parts = parts or [measures_xml]
    plist = "".join(f'<score-part id="P{i}"><part-name>Part {i}</part-name></score-part>'
                    for i in range(len(parts)))
    body = "".join(f'<part id="P{i}">{m}</part>' for i, m in enumerate(parts))
    return (f'<?xml version="1.0"?><score-partwise version="4.0"><part-list>{plist}</part-list>'
            f'{body}</score-partwise>').replace("DIV", str(divisions))


def n(step, octave, dur, alter=0, chord=False, tie=None, voice=1):
    return (f'<note>{"<chord/>" if chord else ""}<pitch><step>{step}</step>'
            f'{f"<alter>{alter}</alter>" if alter else ""}<octave>{octave}</octave></pitch>'
            f'<duration>{dur}</duration>{f"<tie type=\"{tie}\"/>" if tie else ""}'
            f'<voice>{voice}</voice></note>')


def rest(dur):
    return f"<note><rest/><duration>{dur}</duration></note>"


ATTR = "<attributes><divisions>DIV</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>"
TEMPO60 = '<direction><sound tempo="60"/></direction>'


class MusicXmlTests(unittest.TestCase):
    def write(self, text, suffix=".musicxml"):
        f = tempfile.NamedTemporaryFile(suffix=suffix, delete=False, mode="w")
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_chords_ties_alter_backup(self):
        m1 = (f'<measure number="1">{ATTR}{TEMPO60}'
              + n("C", 4, 2) + n("E", 4, 2, chord=True)
              + n("F", 4, 1, alter=1) + n("G", 4, 1, tie="start")
              + "<backup><duration>4</duration></backup>"
              + n("C", 3, 4, voice=2) + "</measure>")
        m2 = '<measure number="2">' + n("G", 4, 4, tie="stop") + "</measure>"
        m3 = '<measure number="3">' + rest(2) + n("B", 3, 2, alter=-1) + "</measure>"
        mf = musicxml.load(self.write(score(m1 + m2 + m3)))
        self.assertEqual(times(mf), [(0, 48), (0, 60), (0, 64), (2, 66), (3, 67), (10, 58)])
        self.assertAlmostEqual(mf.duration, 12)
        self.assertEqual(mf.tracks[0].name, "Part 0")

    def test_divisions_and_default_tempo(self):
        m = f'<measure number="1">{ATTR}' + n("C", 4, 2) + n("D", 4, 2) + "</measure>"
        mf = musicxml.load(self.write(score(m, divisions=2)))
        self.assertEqual(times(mf), [(0, 60), (0.5, 62)])  # 120 bpm default

    def test_tempo_change_mid_piece(self):
        m1 = f'<measure number="1">{ATTR}{TEMPO60}' + n("C", 4, 4) + "</measure>"
        m2 = ('<measure number="2"><direction><direction-type><metronome><beat-unit>half</beat-unit>'
              '<per-minute>60</per-minute></metronome></direction-type></direction>'
              + n("D", 4, 2) + n("E", 4, 2) + "</measure>")
        mf = musicxml.load(self.write(score(m1 + m2)))
        self.assertEqual(times(mf), [(0, 60), (4, 62), (5, 64)])  # half=60 -> quarter=120

    def test_repeats_with_endings(self):
        fwd = '<barline location="left"><repeat direction="forward"/></barline>'
        bwd = '<barline location="right"><ending number="1" type="stop"/><repeat direction="backward"/></barline>'
        e1 = '<barline location="left"><ending number="1" type="start"/></barline>'
        e2s = '<barline location="left"><ending number="2" type="start"/></barline>'
        e2e = '<barline location="right"><ending number="2" type="discontinue"/></barline>'
        ms = (f'<measure number="1">{ATTR}{TEMPO60}' + n("C", 4, 4) + "</measure>"
              + f'<measure number="2">{fwd}' + n("D", 4, 4) + "</measure>"
              + f'<measure number="3">{e1}' + n("E", 4, 4) + f"{bwd}</measure>"
              + f'<measure number="4">{e2s}' + n("F", 4, 4) + f"{e2e}</measure>"
              + '<measure number="5">' + n("G", 4, 4) + "</measure>")
        mf = musicxml.load(self.write(score(ms)))
        self.assertEqual([p for _, p in times(mf)], [60, 62, 64, 62, 65, 67])
        self.assertEqual([t for t, _ in times(mf)], [0, 4, 8, 12, 16, 20])

    def test_simple_repeat_twice_and_parts_aligned(self):
        bwd = '<barline location="right"><repeat direction="backward"/></barline>'
        p0 = f'<measure number="1">{ATTR}{TEMPO60}' + n("C", 5, 4) + f"{bwd}</measure>"
        p1 = f'<measure number="1">{ATTR}' + n("C", 3, 2) + n("G", 3, 2) + f"{bwd}</measure>"
        mf = musicxml.load(self.write(score(None, parts=[p0, p1])))
        self.assertEqual(times(mf), [(0, 48), (0, 72), (2, 55), (4, 48), (4, 72), (6, 55)])
        self.assertEqual([n.track for n in mf.notes][:2], [1, 0])

    def test_compressed_mxl(self):
        xml = score(f'<measure number="1">{ATTR}' + n("A", 4, 4) + "</measure>")
        path = self.write("", suffix=".mxl")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml",
                       '<container><rootfiles><rootfile full-path="score/s.xml"/></rootfiles></container>')
            z.writestr("score/s.xml", xml)
        self.assertEqual(times(musicxml.load(path)), [(0, 69)])

    def test_bad_files(self):
        with self.assertRaises(MidiError):
            musicxml.load(self.write("<html></html>"))
        with self.assertRaises(MidiError):
            musicxml.load(self.write("not xml at all"))


class LoaderTests(unittest.TestCase):
    def test_txt_through_song_build_and_midi_roundtrip(self):
        d = tempfile.mkdtemp()
        src = os.path.join(d, "s.txt")
        with open(src, "w") as f:
            f.write("[8wt] y u")
        s = song.build(src, song.SongOptions(sheet_step=0.5))
        self.assertEqual([[k.char for k in c.keys] for c in s.chords], [["8", "w", "t"], ["y"], ["u"]])
        self.assertAlmostEqual(s.chords[2].time, 1.0)

        out = os.path.join(d, "s.mid")
        save(s.source, out)
        back = midi.load(out)
        self.assertEqual([(round(n.time, 3), n.pitch) for n in back.notes],
                         [(round(n.time, 3), n.pitch) for n in s.source.notes])

    def test_every_extension_is_routed(self):
        for ext in loaders.SUPPORTED:
            self.assertTrue(ext.startswith("."))
        self.assertIn(".pdf", loaders.SUPPORTED)
        self.assertIn(".mscz", loaders.SUPPORTED)


if __name__ == "__main__":
    unittest.main()
