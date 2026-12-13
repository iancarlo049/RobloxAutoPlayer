"""Downloader tests against a local HTTP server (no internet needed)."""
import http.server
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from autopiano import download  # noqa: E402
from autopiano.midi import MidiError  # noqa: E402

MIDI = b"MThd\x00\x00\x00\x06\x00\x00\x00\x01\x01\xe0MTrk\x00\x00\x00\x04\x00\xff\x2f\x00"
FILES = {
    "/song.mid": (MIDI, {}),
    "/get?id=7": (MIDI, {"Content-Disposition": 'attachment; filename="Cool Song.mid"'}),
    "/noext": (MIDI, {}),
    "/page.html": (b"<!DOCTYPE html><html>hi</html>", {}),
    "/score.xml": (b'<?xml version="1.0"?><score-partwise/>', {}),
    "/evil": (MIDI, {"Content-Disposition": 'attachment; filename="../../etc/x.mid"'}),
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body, headers = FILES.get(self.path, (None, None))
        if body is None:
            self.send_error(404)
            return
        self.send_response(200)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class DownloadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_port}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)

    def dl(self, path):
        return download.download(self.base + path, self.dir)

    def test_names(self):
        self.assertEqual(os.path.basename(self.dl("/song.mid")), "song.mid")
        self.assertEqual(os.path.basename(self.dl("/song.mid")), "song (2).mid")
        self.assertEqual(os.path.basename(self.dl("/get?id=7")), "Cool Song.mid")
        self.assertEqual(os.path.basename(self.dl("/noext")), "noext.mid")   # sniffed
        self.assertEqual(os.path.basename(self.dl("/score.xml")), "score.xml")

    def test_path_traversal_is_neutralised(self):
        p = self.dl("/evil")
        self.assertEqual(os.path.dirname(p), self.dir)

    def test_rejects_web_pages_and_bad_links(self):
        with self.assertRaises(MidiError):
            self.dl("/page.html")
        with self.assertRaises(MidiError):
            self.dl("/missing.mid")
        with self.assertRaises(MidiError):
            download.download("file:///etc/passwd", self.dir)

    def test_musescore_needs_account(self):
        with self.assertRaises(download.LoginRequired) as cm:
            download.download("https://musescore.com/user/123/scores/456", self.dir)
        self.assertIn("musescore.com", cm.exception.url)
        self.assertEqual(os.listdir(self.dir), [])

    def test_share_link_rewrites(self):
        self.assertEqual(download._direct_link("https://drive.google.com/file/d/AbC-1/view?usp=sharing"),
                         "https://drive.google.com/uc?export=download&id=AbC-1")
        self.assertEqual(download._direct_link("https://github.com/u/r/blob/main/a b.mid"),
                         "https://raw.githubusercontent.com/u/r/main/a b.mid")
        self.assertTrue(download._direct_link("https://www.dropbox.com/s/x/a.mid?dl=0").endswith("dl=1"))

    def test_import_file(self):
        src = os.path.join(self.dir, "x.mid")
        with open(src, "wb") as f:
            f.write(MIDI)
        dest_dir = os.path.join(self.dir, "songs")
        a = download.import_file(src, dest_dir)
        b = download.import_file(src, dest_dir)   # same file again: not duplicated
        self.assertEqual(a, b)
        self.assertEqual(os.listdir(dest_dir), ["x.mid"])


if __name__ == "__main__":
    unittest.main()
