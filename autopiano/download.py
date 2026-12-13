"""Get song files from a link or from the Downloads folder into songs/."""
from __future__ import annotations

import email.message
import glob
import os
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request

from .loaders import SUPPORTED
from .midi import MidiError

SONGS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "songs")
MAX_BYTES = 50 * 1024 * 1024
USER_AGENT = "autopiano/1.0"

# Content sniffing: what the first bytes say the file is.
MAGIC = [
    (b"MThd", ".mid"), (b"RIFF", ".mid"), (b"PK\x03\x04", ".mxl"),
    (b"%PDF", ".pdf"), (b"\x89PNG", ".png"), (b"\xff\xd8\xff", ".jpg"),
    (b"II*\x00", ".tif"), (b"MM\x00*", ".tif"),
]


class LoginRequired(MidiError):
    """The link is a page on a site that only allows downloads from your account."""

    def __init__(self, url, site):
        self.url = url
        super().__init__(
            f"{site} only lets you download scores through your own account, so this "
            f"player doesn't fetch them directly.\n\n"
            f"1. Open the page in your browser, log in, and press Download.\n"
            f"   Choose MIDI or MusicXML (PDF works too, but is read less accurately).\n"
            f"2. Back here, click \"Import latest download\" (CLI: play.py --import-latest).")


def _safe_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/"))
    name = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", name).strip(" .")
    return name[:120] or "song"


def _unique(path: str) -> str:
    base, ext = os.path.splitext(path)
    i = 2
    while os.path.exists(path):
        path = f"{base} ({i}){ext}"
        i += 1
    return path


def _sniff(head: bytes) -> str | None:
    for magic, ext in MAGIC:
        if head.startswith(magic):
            return ext
    text = head.lstrip()[:400].lower()
    if b"score-partwise" in head.lower():
        return ".musicxml"
    if text.startswith((b"<!doctype html", b"<html")):
        return ".html"
    return None


def _direct_link(url: str) -> str:
    """Rewrite share links of common hosts to their direct-download form."""
    p = urllib.parse.urlparse(url)
    host = p.netloc.lower()
    if host.endswith("drive.google.com"):
        m = re.search(r"/file/d/([\w-]+)", p.path) or re.search(r"[?&]id=([\w-]+)", "?" + p.query)
        if m:
            return f"https://drive.google.com/uc?export=download&id={m.group(1)}"
    if host.endswith("dropbox.com"):
        q = urllib.parse.parse_qs(p.query)
        q["dl"] = ["1"]
        return urllib.parse.urlunparse(p._replace(query=urllib.parse.urlencode(q, doseq=True)))
    if host == "github.com" and "/blob/" in p.path:
        return urllib.parse.urlunparse(p._replace(netloc="raw.githubusercontent.com",
                                                  path=p.path.replace("/blob/", "/", 1)))
    return url


def download(url: str, dest_dir: str = SONGS_DIR) -> str:
    """Download a song file from a direct link. Returns the saved path."""
    url = url.strip()
    p = urllib.parse.urlparse(url)
    if p.scheme not in ("http", "https"):
        raise MidiError("Please paste a link starting with http:// or https://")
    host = p.netloc.lower()
    if host == "musescore.com" or host.endswith(".musescore.com"):
        raise LoginRequired(url, "MuseScore.com")

    req = urllib.request.Request(_direct_link(url), headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read(MAX_BYTES + 1)
            final_url = resp.geturl()
            disposition = resp.headers.get("Content-Disposition", "")
    except urllib.error.HTTPError as e:
        e.close()
        raise MidiError(f"Download failed: the server answered {e.code} {e.reason}") from None
    except OSError as e:
        raise MidiError(f"Download failed: {e}") from None
    if len(data) > MAX_BYTES:
        raise MidiError("That file is larger than 50 MB; it's probably not a song file.")

    # File name: Content-Disposition, else the URL path.
    name = ""
    if disposition:
        msg = email.message.Message()
        msg["content-disposition"] = disposition
        name = msg.get_filename() or ""
    if not name:
        name = urllib.parse.unquote(os.path.basename(urllib.parse.urlparse(final_url).path))
    name = _safe_name(name)
    stem, ext = os.path.splitext(name)

    kind = _sniff(data[:1024])
    if kind == ".html" or (kind is None and ext.lower() not in SUPPORTED):
        raise MidiError("That link leads to a web page, not a song file. Use the page's "
                        "download button, or copy the direct link to the .mid / .mxl / .pdf file.")
    if ext.lower() not in SUPPORTED:
        ext = kind
    elif kind and kind != ".musicxml" and ext.lower() not in _same_family(kind):
        ext = kind  # e.g. a ".txt" name that is really a MIDI file

    os.makedirs(dest_dir, exist_ok=True)
    path = _unique(os.path.join(dest_dir, (stem or "song") + ext))
    with open(path, "wb") as f:
        f.write(data)
    return path


def _same_family(kind: str):
    return {
        ".mid": (".mid", ".midi", ".kar", ".rmi"),
        ".mxl": (".mxl", ".mscz"),           # both are zip files
        ".jpg": (".jpg", ".jpeg"),
        ".tif": (".tif", ".tiff"),
    }.get(kind, (kind,))


def downloads_dir() -> str:
    try:  # honour a localised XDG Downloads folder (e.g. ~/Descargas)
        cfg = os.path.expanduser("~/.config/user-dirs.dirs")
        with open(cfg, encoding="utf-8") as f:
            for line in f:
                if line.startswith("XDG_DOWNLOAD_DIR="):
                    d = line.split("=", 1)[1].strip().strip('"').replace("$HOME", os.path.expanduser("~"))
                    if os.path.isdir(d):
                        return d
    except OSError:
        pass
    return os.path.expanduser("~/Downloads")


def latest_download(exts=SUPPORTED) -> str | None:
    """Newest file in the Downloads folder that the player can read.
    Callers should confirm with the user: it may be an unrelated PDF."""
    d = downloads_dir()
    files = [f for f in glob.glob(os.path.join(d, "*"))
             if os.path.isfile(f) and f.lower().endswith(exts)]
    if not files:
        return None
    return max(files, key=os.path.getmtime)


def import_file(src: str, dest_dir: str = SONGS_DIR) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, _safe_name(os.path.basename(src)))
    if os.path.exists(dest) and os.path.getsize(dest) == os.path.getsize(src):
        return dest  # already imported
    dest = _unique(dest)
    shutil.copy2(src, dest)
    return dest
