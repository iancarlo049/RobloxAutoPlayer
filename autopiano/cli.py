"""Command-line interface."""
from __future__ import annotations

import argparse
import os
import sys
import threading
import time

from . import song as songmod
from .hotkeys import Hotkeys
from .keyboard import open_keyboard
from .player import Player

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(p: int) -> str:
    return f"{NOTE_NAMES[p % 12]}{p // 12 - 1}"


def fmt_time(s: float) -> str:
    return f"{int(s // 60)}:{int(s % 60):02d}"


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        prog="play.py",
        description="Auto-play songs on the Jujutsu Shenanigans (Roblox) piano.")
    ap.add_argument("midi", metavar="FILE_OR_LINK", nargs="?",
                    help="MIDI (.mid), MusicXML (.musicxml/.mxl), letter sheet (.txt), "
                         "MuseScore (.mscz) or PDF/image score; or a direct http(s) link "
                         "to one (it is saved into songs/)")
    ap.add_argument("--import-latest", action="store_true",
                    help="copy the newest song file from your Downloads folder into songs/ and use it")
    ap.add_argument("-s", "--speed", type=float, default=1.0, help="tempo multiplier (default 1.0)")
    ap.add_argument("-t", "--transpose", type=int, default=None,
                    help="transpose in semitones (default: auto octave shift to fit the keyboard)")
    ap.add_argument("--full88", action="store_true",
                    help="use Ctrl+key for notes outside C2-C7 (only if the piano supports 88 keys)")
    ap.add_argument("--drums", action="store_true", help="include channel-10 drum notes")
    ap.add_argument("--tracks", help="comma-separated track numbers to play (see --info)")
    ap.add_argument("--step", type=float, default=250,
                    help="ms per step for .txt letter sheets (default 250)")
    ap.add_argument("--max-chord", type=int, default=0, help="max keys pressed at once (0 = no limit)")
    ap.add_argument("--chord-window", type=float, default=12, help="ms; notes this close form one chord")
    ap.add_argument("--key-gap", type=float, default=1.0, help="ms between key events (default 1)")
    ap.add_argument("--hold", type=float, default=0.0, help="ms to hold plain keys down (default 0)")
    ap.add_argument("-c", "--countdown", type=float, default=None,
                    help="seconds before playing (default: wait for F6 if hotkeys work, else 3)")
    ap.add_argument("--loop", action="store_true", help="repeat the song until stopped")
    ap.add_argument("--info", action="store_true", help="show tracks/range and exit")
    ap.add_argument("--sheet", action="store_true", help="print the song as a key sheet and exit")
    ap.add_argument("--save-midi", metavar="OUT.mid", help="also save the song as a MIDI file")
    ap.add_argument("--dry-run", action="store_true", help="print keys instead of pressing them")
    return ap.parse_args(argv)


def options_from_args(a) -> songmod.SongOptions:
    return songmod.SongOptions(
        transpose=a.transpose,
        full88=a.full88,
        include_drums=a.drums,
        tracks={int(x) for x in a.tracks.split(",")} if a.tracks else None,
        chord_window=a.chord_window / 1000,
        max_chord=a.max_chord,
        sheet_step=a.step / 1000,
    )


def print_info(s: songmod.Song):
    mf = s.source
    print(f"Song:      {s.name}")
    print(f"Length:    {fmt_time(s.duration)}  ({len(s.chords)} chords, {len(mf.notes)} MIDI notes)")
    print(f"Transpose: {s.transpose:+d} semitones; {s.folded} notes folded by octave to fit")
    print("Tracks:")
    for t in mf.tracks:
        if not t.note_count:
            continue
        chans = ",".join(str(c + 1) for c in sorted(t.channels))
        drum = "  (drums)" if 9 in t.channels else ""
        print(f"  [{t.index:2d}] {t.name or '(unnamed)':28.28s} notes={t.note_count:5d} "
              f"range={note_name(t.lowest)}-{note_name(t.highest)} ch={chans}{drum}")


def main(argv=None):
    a = parse_args(argv)
    from . import download
    if a.import_latest:
        src = download.latest_download()
        if not src:
            print(f"No song files found in {download.downloads_dir()}", file=sys.stderr)
            return 1
        a.midi = download.import_file(src)
        print(f"Imported {os.path.basename(src)} -> {a.midi}")
    elif not a.midi:
        print("Give a file or link (or --import-latest). See --help.", file=sys.stderr)
        return 1
    elif a.midi.startswith(("http://", "https://")):
        try:
            a.midi = download.download(a.midi)
        except download.LoginRequired as e:
            print(e, file=sys.stderr)
            return 1
        except Exception as e:
            print(e, file=sys.stderr)
            return 1
        print(f"Downloaded to {a.midi}")
    try:
        s = songmod.build(a.midi, options_from_args(a))
    except (OSError, Exception) as e:
        print(f"Could not load {a.midi}: {e}", file=sys.stderr)
        return 1

    if a.save_midi:
        from .midiwrite import save
        save(s.source, a.save_midi)
        print(f"Saved {a.save_midi}")
    if a.sheet:
        print(songmod.to_sheet(s))
        return 0
    print_info(s)
    if a.info:
        return 0
    if not s.chords:
        print("No playable notes (try --drums or different --tracks).")
        return 1

    try:
        kb = open_keyboard(a.dry_run)
    except (PermissionError, RuntimeError) as e:
        print(e, file=sys.stderr)
        return 1

    with kb:
        player = Player(kb, key_gap=a.key_gap / 1000, hold=a.hold / 1000)
        player.set_speed(a.speed)
        start_evt = threading.Event()
        cancelled = threading.Event()

        def toggle():
            if not start_evt.is_set():
                start_evt.set()
            elif player.paused:
                print("\n[F6] resumed")
                player.resume()
            else:
                print("\n[F6] paused")
                player.pause()

        def stop():
            print("\n[F7] stopped")
            cancelled.set()
            start_evt.set()
            player.stop()

        def faster():
            player.set_speed(round(player.speed + 0.1, 2))
            print(f"\nspeed {player.speed:.2f}x")

        def slower():
            player.set_speed(round(player.speed - 0.1, 2))
            print(f"\nspeed {player.speed:.2f}x")

        hk = Hotkeys({"f6": toggle, "f7": stop, "f9": slower, "f10": faster})
        problem = None if a.dry_run else hk.start()
        hotkeys_ok = problem is None and not a.dry_run

        if hotkeys_ok:
            print("Hotkeys: F6 start/pause/resume, F7 stop, F9/F10 slower/faster")
        elif problem:
            print(f"Note: {problem}")

        last_draw = [0.0]

        def progress(pos, dur):
            now = time.monotonic()
            if now - last_draw[0] > 0.25 and not a.dry_run:
                last_draw[0] = now
                print(f"\r  {fmt_time(pos)} / {fmt_time(dur)}  ({player.speed:.2f}x) ", end="", flush=True)
        player.on_progress = progress

        try:
            countdown = a.countdown
            if countdown is None and hotkeys_ok:
                print("Click into Roblox, open the piano, then press F6 to start.")
                start_evt.wait()
            else:
                countdown = 3 if countdown is None else countdown
                print(f"Click into Roblox and open the piano. Starting in {countdown:g}s "
                      "(Ctrl+C here to stop)...")
                time.sleep(countdown)

            finished = False
            while not cancelled.is_set():
                finished = player.play(s)
                if not (finished and a.loop):
                    break
                time.sleep(1.0)
            print("\nDone." if finished else "")
        except KeyboardInterrupt:
            player.stop()
            print("\nStopped.")
        finally:
            hk.stop()
    return 0
