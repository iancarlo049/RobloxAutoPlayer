"""MusicXML reader (.musicxml / .xml / compressed .mxl).

Turns a score-partwise document into the same MidiFile structure the MIDI
reader produces. Handles: multiple parts, staves and voices (backup/forward),
chords, ties, tempo marks, transposing instruments, and repeats with
1st/2nd endings. Grace notes and cue notes are not played; D.C./D.S./coda
jumps are not followed.
"""
from __future__ import annotations

import bisect
import zipfile
import xml.etree.ElementTree as ET

from .midi import MidiError, MidiFile, Note, TrackInfo

STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
BEAT_UNITS = {"whole": 4.0, "half": 2.0, "quarter": 1.0, "eighth": 0.5,
              "16th": 0.25, "32nd": 0.125}


def _strip_ns(root):
    for el in root.iter():
        if isinstance(el.tag, str) and "}" in el.tag:
            el.tag = el.tag.split("}", 1)[1]
    return root


def read_xml(path: str) -> ET.Element:
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            name = None
            try:
                container = _strip_ns(ET.fromstring(z.read("META-INF/container.xml")))
                rf = container.find(".//rootfile")
                name = rf.get("full-path") if rf is not None else None
            except KeyError:
                pass
            if not name:
                name = next((n for n in z.namelist()
                             if n.lower().endswith((".xml", ".musicxml"))
                             and not n.startswith("META-INF")), None)
            if not name:
                raise MidiError("compressed MusicXML without a score inside")
            data = z.read(name)
    else:
        with open(path, "rb") as f:
            data = f.read()
    try:
        root = _strip_ns(ET.fromstring(data))
    except ET.ParseError as e:
        raise MidiError(f"invalid MusicXML: {e}") from None
    if root.tag == "score-timewise":
        raise MidiError("score-timewise MusicXML is not supported (re-export as partwise)")
    if root.tag != "score-partwise":
        raise MidiError(f"not a MusicXML score (root element <{root.tag}>)")
    return root


# --------------------------------------------------------------------- repeats
def _barline_info(measure):
    fwd = bwd = False
    times = 2
    ending_start = ending_stop = None
    for bl in measure.findall("barline"):
        rep = bl.find("repeat")
        if rep is not None:
            if rep.get("direction") == "forward":
                fwd = True
            elif rep.get("direction") == "backward":
                bwd = True
                try:
                    times = int(rep.get("times", 2))
                except ValueError:
                    pass
        end = bl.find("ending")
        if end is not None:
            nums = set()
            for part in (end.get("number") or "1").replace(" ", "").split(","):
                if part.isdigit():
                    nums.add(int(part))
            if end.get("type") == "start":
                ending_start = nums
            else:
                ending_stop = nums
    return fwd, bwd, times, ending_start, ending_stop


def measure_order(measures) -> list[int]:
    infos = [_barline_info(m) for m in measures]

    # Which ending (set of pass numbers) each measure belongs to, if any.
    endings = []
    current = None
    for fwd, bwd, times, start, stop in infos:
        if start is not None:
            current = start
        endings.append(current)
        if stop is not None:
            current = None

    order: list[int] = []
    i, n = 0, len(measures)
    repeat_start, pass_no, jumped = 0, 1, False
    played_back = {}
    prev_in_ending = False
    while i < n and len(order) < 20 * n + 100:
        fwd, bwd, times, _, _ = infos[i]
        if fwd and not jumped:
            repeat_start, pass_no = i, 1
        jumped = False
        ending = endings[i]
        if ending is not None and pass_no not in ending:
            i += 1
            continue
        if ending is None and prev_in_ending:
            repeat_start, pass_no = i, 1   # left a 1st/2nd-ending block
        prev_in_ending = ending is not None
        order.append(i)
        if bwd:
            count = played_back.get(i, 0)
            if count < times - 1:
                played_back[i] = count + 1
                pass_no += 1
                i, jumped = repeat_start, True
                prev_in_ending = False
                continue
            played_back[i] = 0
            if ending is None:
                repeat_start, pass_no = i + 1, 1
        i += 1
    return order


# ----------------------------------------------------------------------- notes
def _num(el, default=0.0):
    try:
        return float(el.text) if el is not None and el.text else default
    except ValueError:
        return default


def _tempo_of(direction):
    snd = direction.find(".//sound[@tempo]")
    if snd is not None:
        try:
            return float(snd.get("tempo"))
        except ValueError:
            pass
    met = direction.find(".//metronome")
    if met is not None:
        unit = BEAT_UNITS.get((met.findtext("beat-unit") or "quarter").strip(), 1.0)
        if met.find("beat-unit-dot") is not None:
            unit *= 1.5
        pm = _num(met.find("per-minute"), 0)
        if pm > 0:
            return pm * unit
    return None


def _scan_measure(measure, state, start_q, emit_note, emit_tempo):
    """Walk one measure. state carries divisions/transpose between measures.
    Returns the measure length in quarter notes."""
    cursor = 0.0          # in quarters, relative to measure start
    longest = 0.0
    last_start = 0.0
    for el in measure:
        tag = el.tag
        if tag == "attributes":
            d = el.find("divisions")
            if d is not None and _num(d) > 0:
                state["div"] = _num(d)
            tr = el.find("transpose")
            if tr is not None:
                state["transpose"] = int(_num(tr.find("chromatic"))) + 12 * int(_num(tr.find("octave-change")))
            ts = el.find("time")
            if ts is not None and ts.find("beats") is not None:
                try:
                    beats = sum(float(b) for b in ts.findtext("beats").split("+"))
                    state["bar_q"] = beats * 4.0 / float(ts.findtext("beat-type"))
                except (ValueError, TypeError, ZeroDivisionError):
                    pass
        elif tag == "note":
            dur = _num(el.find("duration")) / state["div"]
            if el.find("grace") is not None:
                continue
            is_chord = el.find("chord") is not None
            start = last_start if is_chord else cursor
            pitch = el.find("pitch")
            ties = {t.get("type") for t in el.findall("tie")}
            ties |= {t.get("type") for t in el.findall("notations/tied")}
            sounding = (pitch is not None and el.find("cue") is None
                        and "stop" not in ties and el.get("print-object") != "no-sound")
            if sounding:
                midi = ((int(_num(pitch.find("octave"), 4)) + 1) * 12
                        + STEPS.get((pitch.findtext("step") or "C").strip(), 0)
                        + round(_num(pitch.find("alter"))) + state["transpose"])
                if 0 <= midi <= 127:
                    emit_note(start_q + start, midi)
            if not is_chord:
                last_start = cursor
                cursor += dur
            longest = max(longest, start + dur)
        elif tag == "backup":
            cursor -= _num(el.find("duration")) / state["div"]
        elif tag == "forward":
            cursor += _num(el.find("duration")) / state["div"]
            longest = max(longest, cursor)
        elif tag in ("direction", "sound"):
            if tag == "direction":
                bpm = _tempo_of(el)
            else:
                try:
                    bpm = float(el.get("tempo") or 0)
                except ValueError:
                    bpm = None
            if bpm and bpm > 0:
                emit_tempo(start_q + cursor, bpm)
    return longest


def load(path: str) -> MidiFile:
    root = read_xml(path)
    names = {sp.get("id"): (sp.findtext("part-name") or "").strip()
             for sp in root.iter("score-part")}
    parts = root.findall("part")
    if not parts:
        raise MidiError("MusicXML score has no parts")

    # Pass 1: length of every measure (longest over all parts), so parts stay aligned.
    n_meas = max(len(p.findall("measure")) for p in parts)
    lengths = [0.0] * n_meas
    bar_lengths = [4.0] * n_meas
    for p in parts:
        state = {"div": 1.0, "transpose": 0, "bar_q": 4.0}
        for mi, m in enumerate(p.findall("measure")):
            ln = _scan_measure(m, state, 0.0, lambda *a: None, lambda *a: None)
            lengths[mi] = max(lengths[mi], ln)
            bar_lengths[mi] = state["bar_q"]
    # A measure empty in every part still lasts a full bar.
    lengths = [ln if ln > 0 else bar for ln, bar in zip(lengths, bar_lengths)]

    order = measure_order(parts[0].findall("measure"))
    starts = []
    q = 0.0
    for mi in order:
        starts.append(q)
        q += lengths[mi]
    total_q = q

    # Pass 2: emit notes and tempo marks along the expanded (repeated) timeline.
    raw_notes = []   # (quarter, pitch, part)
    tempos = {}
    infos = []
    for pi, p in enumerate(parts):
        measures = p.findall("measure")
        state = {"div": 1.0, "transpose": 0, "bar_q": 4.0}
        info = TrackInfo(index=pi, name=names.get(p.get("id"), ""))
        # Attributes carry over in score order, so replay unique measures
        # sequentially to keep divisions right even after repeat jumps.
        states_at = []
        for m in measures:
            states_at.append(dict(state))
            _scan_measure(m, state, 0.0, lambda *a: None, lambda *a: None)
        for oi, mi in enumerate(order):
            if mi >= len(measures):
                continue
            st = dict(states_at[mi])

            def note(qpos, pitch, _pi=pi, _info=info):
                raw_notes.append((qpos, pitch, _pi))
                _info.note_count += 1
                _info.lowest = min(_info.lowest, pitch)
                _info.highest = max(_info.highest, pitch)

            def tempo(qpos, bpm):
                tempos.setdefault(round(qpos, 6), bpm)

            _scan_measure(measures[mi], st, starts[oi], note, tempo)
        info.channels = {0} if info.note_count else set()
        infos.append(info)

    # Quarter-note positions -> seconds through the tempo map.
    marks = sorted(tempos.items())
    if not marks or marks[0][0] > 0:
        marks.insert(0, (0.0, marks[0][1] if marks else 120.0))
    seg_q, seg_s, seg_bpm = [], [], []
    s = 0.0
    for k, (qpos, bpm) in enumerate(marks):
        if k:
            s += (qpos - marks[k - 1][0]) * 60.0 / marks[k - 1][1]
        seg_q.append(qpos)
        seg_s.append(s)
        seg_bpm.append(bpm)

    def to_sec(qpos):
        k = max(0, bisect.bisect_right(seg_q, qpos) - 1)
        return seg_s[k] + (qpos - seg_q[k]) * 60.0 / seg_bpm[k]

    notes = [Note(to_sec(qp), pitch, 80, 0, pi) for qp, pitch, pi in raw_notes]
    notes.sort(key=lambda n: (n.time, n.pitch))
    return MidiFile(notes=notes, tracks=infos, duration=to_sec(total_q))
