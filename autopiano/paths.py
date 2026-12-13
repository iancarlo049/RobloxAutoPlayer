"""Where songs are kept, both from source and as a packaged .exe."""
from __future__ import annotations

import os
import shutil
import sys

FROZEN = getattr(sys, "frozen", False)  # set by PyInstaller

if FROZEN:
    # The code is unpacked to a temp folder that is deleted on exit, so keep
    # songs next to the .exe instead.
    BASE_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SONGS_DIR = os.path.join(BASE_DIR, "songs")
CACHE_DIR = os.path.join(SONGS_DIR, ".cache")


def ensure_songs_dir():
    """Create songs/ if missing; the .exe also puts its bundled songs there."""
    if os.path.isdir(SONGS_DIR):
        return
    bundled = os.path.join(getattr(sys, "_MEIPASS", ""), "songs")
    if FROZEN and os.path.isdir(bundled):
        shutil.copytree(bundled, SONGS_DIR)
    else:
        os.makedirs(SONGS_DIR)
