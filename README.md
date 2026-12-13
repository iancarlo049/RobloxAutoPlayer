# JJS Piano Auto Player

Plays songs on the piano in **Jujutsu Shenanigans** (Roblox) by pressing
the piano's keys for you. Reads MIDI files, sheet music (MusicXML, MuseScore,
PDF / image scores), and Roblox-style letter sheets. Pure Python 3 with only the standard library: no `pip install` needed.

- **Linux** (Wayland or X11, Roblox through Sober): keys come from a virtual
  keyboard on `/dev/uinput`, so the game sees them as real key presses.
- **Windows**: uses `SendInput` with hardware scancodes.

## Supported files

| Type | Extensions | Notes |
|---|---|---|
| MIDI | `.mid .midi .kar .rmi` | exact |
| MusicXML | `.musicxml .mxl .xml` | exact notes/rhythm/tempo, repeats with 1st/2nd endings. Export from MuseScore, Sibelius, Finale, Dorico, or download from musescore.com |
| Letter sheet | `.txt` | Virtual Piano / Roblox sheets. Rhythm is approximate (see below) |
| MuseScore | `.mscz .mscx` | needs MuseScore: `flatpak install flathub org.musescore.MuseScore` |
| PDF / image score | `.pdf .png .jpg .tif` | needs Audiveris (optical music recognition): `flatpak install flathub org.audiveris.audiveris` |

MuseScore and PDF/image files are converted once and cached in `songs/.cache/`.
Reading a PDF takes a minute or more per page, and recognition is never perfect.
Clean, printed scores at 300 dpi work best. Use `--save-midi out.mid` to listen
to what was recognised before playing it in-game.

### Getting songs from the internet

- **Download from link…** (GUI) or `python3 play.py <link>` downloads a song
  file from a direct link into `songs/` and loads it. Google Drive, Dropbox
  and GitHub share links are converted to direct downloads automatically.
- **MuseScore.com** only allows downloads through your own account, so the
  player doesn't fetch those itself. Pasting a musescore.com link opens the page
  in your browser. Log in, press Download (MIDI or MusicXML is best), then click
  **Import latest download** (or `python3 play.py --import-latest`). That
  copies the newest song file from your Downloads folder into `songs/`.

### Letter sheet notation

```
t y u        one step apart (spaces)
tyu          half a step apart (quick)
[tuo]        chord
[t u o]      fast roll
|   -        rest of 2 steps / 1 step
# comment    ignored line (use for titles: letters would be read as notes!)
```

Step length is 250 ms by default (`--step 300`, or "Letter-sheet step" in the GUI).
In the GUI, **Paste letter sheet…** saves a copied sheet into `songs/` and loads it.

## Usage

```bash
python3 play.py                       # GUI: pick a song from songs/, press Play
python3 play.py "songs/song.mid"      # command line
python3 play.py song.mid --help       # all options
```

1. Put your files (any supported type) into `songs/`.
2. In Roblox, sit at / open the piano.
3. Start playback, then click into the Roblox window before the countdown ends.

### Hotkeys (work while Roblox is focused)

| Key | Action |
|-----|--------|
| F6  | start / pause / resume |
| F7  | stop |
| F9 / F10 | slower / faster (CLI) |

On Linux, global hotkeys need read access to your keyboard:
`sudo usermod -aG input $USER`, then log out and back in. Without that, use
the GUI buttons or the countdown and Ctrl+C.

### Useful CLI options

| Option | What it does |
|---|---|
| `-s 1.2` | play at 120% speed |
| `-t -12` | transpose (semitones). Default: automatic octave shift to fit the keyboard |
| `--info` | list tracks, note ranges, and how many notes had to be octave-folded |
| `--tracks 1,3` | only play some tracks (e.g. drop a bass or accompaniment track) |
| `--drums` | include channel-10 percussion (skipped by default) |
| `--full88` | use Ctrl+key for notes below C2 / above C7, if the piano has an 88-key mode |
| `--max-chord 6` | cap keys per chord (huge chords can drop notes in game) |
| `--key-gap 2` / `--hold 15` | slow down key events if the game misses notes |
| `--sheet` | print the song as a virtual-piano letter sheet |
| `--step 300` | ms per step for `.txt` letter sheets |
| `--save-midi out.mid` | also save what was read as MIDI (check a PDF/OMR result) |
| `--dry-run` | print the keys instead of pressing them |
| `--loop` | repeat the song |

## How notes map to keys

The piano uses the standard Roblox 61-key layout (C2–C7):

```
1!2@34$5%6^78*9(0qQwWeErtTyYuiIoOpPasSdDfgGhHjJklLzZxcCvVbBnm
```

White keys are plain keys. Black keys are Shift + key (uppercase letters and
number-row symbols). Middle C is `t`. Notes outside the range are moved by
whole octaves until they fit. If the in-game piano uses a different layout,
edit `LAYOUT_61` in `autopiano/keymap.py`.

## Tips

- Piano-only MIDIs sound best. Use `--info` and `--tracks` to strip drums, bass, etc.
- If notes are missed in dense passages, try `--key-gap 2 --hold 10` or `--max-chord 6`.
- Your keyboard layout must be US QWERTY (or compatible) while playing.

## Tests

```bash
python3 -m unittest discover tests
python3 tests/make_demo.py     # regenerates songs/Ode to Joy (demo).mid
```
