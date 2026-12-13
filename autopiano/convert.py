"""External converters, with a cache so each file is converted only once.

* MuseScore (.mscz / .mscx -> .mid): MuseScore's own playback export, so
  repeats, D.C./D.S. and ornaments come out right.
* Audiveris (PDF / image -> .mxl): optical music recognition. Slow (often
  a minute or more per page) and not perfect, so check the result.

Each tool is found either on PATH or as an installed Flatpak.
"""
from __future__ import annotations

import glob
import hashlib
import os
import shutil
import subprocess

from .midi import MidiError

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "songs", ".cache")

TOOLS = {
    "musescore": {
        "commands": ["mscore", "musescore", "mscore4portable", "musescore4", "MuseScore4", "mscore3"],
        "flatpak": "org.musescore.MuseScore",
        "install": "flatpak install flathub org.musescore.MuseScore   (or https://musescore.org)",
    },
    "audiveris": {
        "commands": ["audiveris", "Audiveris"],
        "flatpak": "org.audiveris.audiveris",
        "install": "flatpak install flathub org.audiveris.audiveris   (or https://github.com/Audiveris/audiveris/releases)",
    },
}


def _flatpak_installed(app_id: str) -> bool:
    if not shutil.which("flatpak"):
        return False
    try:
        out = subprocess.run(["flatpak", "info", app_id], capture_output=True, timeout=20)
        return out.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def find_tool(name: str, dirs=()) -> list[str] | None:
    """Command prefix to run the tool, or None. dirs: folders it must access."""
    spec = TOOLS[name]
    for cmd in spec["commands"]:
        path = shutil.which(cmd)
        if path:
            return [path]
    if _flatpak_installed(spec["flatpak"]):
        fs = [f"--filesystem={os.path.abspath(d)}" for d in dirs]
        return ["flatpak", "run", *fs, spec["flatpak"]]
    return None


def _cache_path(src: str, tag: str) -> str:
    st = os.stat(src)
    h = hashlib.sha1(f"{os.path.abspath(src)}|{st.st_size}|{st.st_mtime_ns}|{tag}".encode()).hexdigest()[:16]
    stem = os.path.splitext(os.path.basename(src))[0]
    return os.path.join(CACHE_DIR, f"{stem}.{h}")


def _run(cmd, timeout, what):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MidiError(f"{what} took longer than {timeout // 60} minutes; gave up") from None
    return proc


def musescore_to_midi(src: str) -> str:
    out = _cache_path(src, "mscore") + ".mid"
    if os.path.exists(out):
        return out
    tool = find_tool("musescore", dirs=[os.path.dirname(os.path.abspath(src)), CACHE_DIR])
    if not tool:
        raise MidiError("MuseScore files need MuseScore installed:\n  " + TOOLS["musescore"]["install"])
    os.makedirs(CACHE_DIR, exist_ok=True)
    proc = _run([*tool, "-o", out, os.path.abspath(src)], 300, "MuseScore")
    if not os.path.exists(out):
        raise MidiError(f"MuseScore could not convert the file:\n{(proc.stderr or proc.stdout)[-800:]}")
    return out


def audiveris_to_mxl(src: str, log=print) -> list[str]:
    """Returns the .mxl file(s), one per movement, in order."""
    out_dir = _cache_path(src, "omr")
    found = sorted(glob.glob(os.path.join(out_dir, "**", "*.mxl"), recursive=True))
    if found:
        return found
    tool = find_tool("audiveris", dirs=[os.path.dirname(os.path.abspath(src)), CACHE_DIR])
    if not tool:
        raise MidiError("PDF / image scores need Audiveris (optical music recognition):\n  "
                        + TOOLS["audiveris"]["install"])
    os.makedirs(out_dir, exist_ok=True)
    log("Reading the score with Audiveris (optical music recognition), this can take a few minutes…")
    proc = _run([*tool, "-batch", "-export", "-output", out_dir, "--", os.path.abspath(src)],
                1800, "Audiveris")
    found = sorted(glob.glob(os.path.join(out_dir, "**", "*.mxl"), recursive=True))
    if not found:
        shutil.rmtree(out_dir, ignore_errors=True)
        detail = (proc.stdout + proc.stderr)[-1200:]
        raise MidiError("Audiveris could not recognise any music in this file. Clean, high-resolution "
                        f"(300 dpi) printed scores work best.\n{detail}")
    return found
