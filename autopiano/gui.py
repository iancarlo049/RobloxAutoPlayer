"""Small Tkinter front-end."""
from __future__ import annotations

import os
import queue
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from . import download, loaders, song as songmod
from .cli import fmt_time
from .hotkeys import Hotkeys
from .keyboard import open_keyboard
from .player import Player
from .pianoview import PianoView
from .keymap import CTRL

SONGS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "songs")


class App:
    def __init__(self, root: tk.Tk, dry_run: bool = False):
        self.root = root
        self.dry_run = dry_run
        self.kb = None
        self.player: Player | None = None
        self.thread: threading.Thread | None = None
        self.song: songmod.Song | None = None
        self.path: str | None = None
        self.events: queue.Queue = queue.Queue()
        self._countdown_job = None
        self._load_gen = 0

        root.title("JJS Piano Auto Player")
        root.minsize(820, 600)
        root.attributes("-topmost", True)  # stay visible over the game window

        # -- song list ----------------------------------------------------------
        top = ttk.Frame(root, padding=8)
        top.pack(fill="both", expand=True)

        bar = ttk.Frame(top)
        bar.pack(fill="x")
        ttk.Label(bar, text="Songs folder:").pack(side="left")
        ttk.Button(bar, text="Refresh", command=self.refresh).pack(side="right")
        ttk.Button(bar, text="Open file…", command=self.open_file).pack(side="right", padx=4)
        ttk.Button(bar, text="Paste letter sheet…", command=self.paste_sheet).pack(side="right")
        bar2 = ttk.Frame(top)
        bar2.pack(fill="x", pady=(4, 0))
        ttk.Button(bar2, text="Download from link…", command=self.download_link).pack(side="left")
        ttk.Button(bar2, text="Import latest download", command=self.import_latest).pack(side="left", padx=4)

        self.listbox = tk.Listbox(top, height=10, activestyle="dotbox", exportselection=False)
        self.listbox.pack(fill="both", expand=True, pady=4)
        self.listbox.bind("<<ListboxSelect>>", lambda e: self.select_from_list())
        self.files: list[str] = []

        # -- options ------------------------------------------------------------
        opts = ttk.LabelFrame(top, text="Options", padding=6)
        opts.pack(fill="x", pady=4)

        self.speed = tk.DoubleVar(value=1.0)
        ttk.Label(opts, text="Speed").grid(row=0, column=0, sticky="w")
        ttk.Scale(opts, from_=0.25, to=2.0, variable=self.speed,
                  command=lambda v: self.on_speed()).grid(row=0, column=1, sticky="ew", padx=4)
        self.speed_lbl = ttk.Label(opts, text="1.00x", width=6)
        self.speed_lbl.grid(row=0, column=2)

        self.auto_tr = tk.BooleanVar(value=True)
        self.transpose = tk.IntVar(value=0)
        ttk.Label(opts, text="Transpose").grid(row=1, column=0, sticky="w")
        trf = ttk.Frame(opts)
        trf.grid(row=1, column=1, sticky="w", padx=4)
        ttk.Checkbutton(trf, text="auto", variable=self.auto_tr, command=self.reload).pack(side="left")
        ttk.Spinbox(trf, from_=-24, to=24, width=5, textvariable=self.transpose,
                    command=self.manual_transpose).pack(side="left", padx=6)

        self.full88 = tk.BooleanVar(value=False)
        self.drums = tk.BooleanVar(value=False)
        self.countdown = tk.IntVar(value=3)
        chk = ttk.Frame(opts)
        chk.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(chk, text="88-key (Ctrl) mode", variable=self.full88,
                        command=self.reload).pack(side="left")
        ttk.Checkbutton(chk, text="Include drums", variable=self.drums,
                        command=self.reload).pack(side="left", padx=10)
        ttk.Label(chk, text="Countdown (s)").pack(side="left", padx=(10, 2))
        ttk.Spinbox(chk, from_=0, to=10, width=4, textvariable=self.countdown).pack(side="left")
        self.step_ms = tk.IntVar(value=250)
        ttk.Label(chk, text="Letter-sheet step (ms)").pack(side="left", padx=(10, 2))
        ttk.Spinbox(chk, from_=50, to=1000, increment=25, width=5, textvariable=self.step_ms,
                    command=self.reload_if_sheet).pack(side="left")
        opts.columnconfigure(1, weight=1)

        # -- transport ----------------------------------------------------------
        self.info = ttk.Label(top, text="Pick a song.", justify="left")
        self.info.pack(fill="x", pady=(4, 0))
        self.progress = ttk.Progressbar(top, maximum=1.0)
        self.progress.pack(fill="x", pady=4)
        self.time_lbl = ttk.Label(top, text="0:00 / 0:00")
        self.time_lbl.pack()

        btns = ttk.Frame(top)
        btns.pack(pady=6)
        self.play_btn = ttk.Button(btns, text="▶ Play", command=lambda: self.play(countdown=True))
        self.pause_btn = ttk.Button(btns, text="⏸ Pause", command=self.toggle_pause)
        self.stop_btn = ttk.Button(btns, text="■ Stop", command=self.stop)
        for b in (self.play_btn, self.pause_btn, self.stop_btn):
            b.pack(side="left", padx=4)

        self.status = ttk.Label(top, text="", foreground="#555")
        self.status.pack(fill="x")

        self.piano = PianoView(top)
        self.piano.pack(pady=(6, 0))

        self.refresh()
        self.root.after(50, self.poll)
        threading.Thread(target=self.init_keyboard, daemon=True).start()

        self.hotkeys = Hotkeys({
            "f6": lambda: self.events.put("hk_toggle"),
            "f7": lambda: self.events.put("hk_stop"),
        })
        problem = None if dry_run else self.hotkeys.start()
        self.hotkey_note = (f"Hotkeys off: {problem}" if problem
                            else "Hotkeys: F6 = play/pause, F7 = stop (work inside Roblox)")
        self.set_status(self.hotkey_note)
        root.protocol("WM_DELETE_WINDOW", self.quit)

    # -- setup ---------------------------------------------------------------------
    def init_keyboard(self):
        try:
            self.kb = open_keyboard(self.dry_run)
            self.events.put("kb_ready")
        except Exception as e:
            self.events.put(("kb_error", str(e)))

    def refresh(self):
        os.makedirs(SONGS_DIR, exist_ok=True)
        self.files = sorted(
            (os.path.join(SONGS_DIR, f) for f in os.listdir(SONGS_DIR)
             if f.lower().endswith(loaders.SUPPORTED)
             and os.path.isfile(os.path.join(SONGS_DIR, f))),
            key=lambda p: os.path.basename(p).lower())
        self.listbox.delete(0, "end")
        for p in self.files:
            stem, ext = os.path.splitext(os.path.basename(p))
            self.listbox.insert("end", f"{stem}   [{ext[1:].lower()}]")

    def open_file(self):
        p = filedialog.askopenfilename(filetypes=loaders.FILE_TYPES)
        if p:
            self.load(p)

    def select_from_list(self):
        sel = self.listbox.curselection()
        if sel:
            self.load(self.files[sel[0]])

    # -- song handling ---------------------------------------------------------------
    def options(self) -> songmod.SongOptions:
        return songmod.SongOptions(
            transpose=None if self.auto_tr.get() else self.transpose.get(),
            full88=self.full88.get(),
            include_drums=self.drums.get(),
            sheet_step=max(20, self.step_ms.get()) / 1000,
        )

    def load(self, path):
        """Load in a worker thread: PDF/MuseScore conversion can take minutes."""
        if self.is_playing():
            self.stop()
        self._load_gen += 1
        gen, opts = self._load_gen, self.options()
        self.song = None
        self.path = path
        self.info.config(text=f"Loading {os.path.basename(path)}…")
        self.set_status("Loading…")

        def work():
            try:
                song = songmod.build(path, opts, log=lambda m: self.events.put(("status", m)))
                self.events.put(("loaded", gen, path, song))
            except Exception as e:
                self.events.put(("load_error", gen, path, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _loaded(self, path, s):
        self.song = s
        self.path = path
        self.set_status(self.hotkey_note)
        if self.auto_tr.get():
            self.transpose.set(s.transpose)
        self.info.config(text=(
            f"{s.name}\n{fmt_time(s.duration)} · {len(s.chords)} chords · "
            f"transpose {s.transpose:+d} · {s.folded} notes octave-folded"))
        self.progress["value"] = 0
        self.time_lbl.config(text=f"0:00 / {fmt_time(s.duration)}")

    def reload(self):
        if self.path:
            self.load(self.path)

    def reload_if_sheet(self):
        if self.path and self.path.lower().endswith(loaders.SHEET_EXT):
            self.reload()

    def _add_and_load(self, path):
        self.refresh()
        if path in self.files:
            idx = self.files.index(path)
            self.listbox.selection_clear(0, "end")
            self.listbox.selection_set(idx)
            self.listbox.see(idx)
        self.load(path)

    def download_link(self):
        win = tk.Toplevel(self.root)
        win.title("Download from link")
        win.attributes("-topmost", True)
        frm = ttk.Frame(win, padding=8)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Paste a direct link to a .mid / .mxl / .musicxml / .pdf file\n"
                            "(Google Drive, Dropbox and GitHub share links work too):").pack(anchor="w")
        url = tk.StringVar()
        entry = ttk.Entry(frm, textvariable=url, width=70)
        entry.pack(fill="x", pady=6)
        entry.focus_set()
        try:
            clip = self.root.clipboard_get().strip()
            if clip.startswith(("http://", "https://")):
                url.set(clip)
        except tk.TclError:
            pass
        msg = ttk.Label(frm, text="", foreground="#555")
        msg.pack(anchor="w")
        btn = ttk.Button(frm, text="Download")
        btn.pack(pady=(6, 0))

        def go(*_):
            link = url.get().strip()
            if not link:
                return
            btn.state(["disabled"])
            msg.config(text="Downloading…")

            def work():
                try:
                    self.events.put(("downloaded", win, download.download(link)))
                except download.LoginRequired as e:
                    self.events.put(("login_required", win, e))
                except Exception as e:
                    self.events.put(("download_error", win, msg, btn, str(e)))
            threading.Thread(target=work, daemon=True).start()
        btn.config(command=go)
        entry.bind("<Return>", go)

    def import_latest(self):
        src = download.latest_download()
        if not src:
            messagebox.showinfo("Import", f"No song files found in {download.downloads_dir()}.")
            return
        if not messagebox.askyesno("Import latest download",
                                   f"Import this file into songs/?\n\n{os.path.basename(src)}"):
            return
        self._add_and_load(download.import_file(src))

    def paste_sheet(self):
        win = tk.Toplevel(self.root)
        win.title("Paste a letter sheet")
        win.attributes("-topmost", True)
        row = ttk.Frame(win, padding=6)
        row.pack(fill="x")
        ttk.Label(row, text="Name:").pack(side="left")
        name = tk.StringVar(value="My sheet")
        ttk.Entry(row, textvariable=name, width=40).pack(side="left", padx=4)
        ttk.Label(win, padding=(6, 0), foreground="#555", text=(
            "[tuo] = chord · t y u = one step apart · tyu = quick · [t u o] = roll · | = rest")).pack(fill="x")
        text = tk.Text(win, width=80, height=16, wrap="word")
        text.pack(fill="both", expand=True, padx=6, pady=6)

        def save():
            body = text.get("1.0", "end").strip()
            if not body:
                return
            safe = "".join(c for c in name.get() if c not in '/\\:*?"<>|').strip() or "sheet"
            path = os.path.join(SONGS_DIR, safe + ".txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write(body + "\n")
            win.destroy()
            self.refresh()
            if path in self.files:
                idx = self.files.index(path)
                self.listbox.selection_clear(0, "end")
                self.listbox.selection_set(idx)
                self.listbox.see(idx)
            self.load(path)
        ttk.Button(win, text="Save to songs/ and load", command=save).pack(pady=(0, 6))

    def manual_transpose(self):
        self.auto_tr.set(False)
        self.reload()

    def on_speed(self):
        v = round(self.speed.get(), 2)
        self.speed_lbl.config(text=f"{v:.2f}x")
        if self.player:
            self.player.set_speed(v)

    # -- transport -------------------------------------------------------------------
    def is_playing(self):
        return self.thread is not None and self.thread.is_alive()

    def play(self, countdown: bool):
        if self.kb is None:
            self.set_status("Keyboard not ready yet…")
            return
        if self.song is None:
            self.set_status("Pick a song first.")
            return
        if self.is_playing() or self._countdown_job:
            return
        secs = self.countdown.get() if countdown else 0
        self._tick(secs)

    def _tick(self, n):
        if n > 0:
            self.set_status(f"Click into Roblox! Starting in {n}…")
            self._countdown_job = self.root.after(1000, self._tick, n - 1)
            return
        self._countdown_job = None
        self._load_gen = 0
        self.player = Player(self.kb)
        self.player.set_speed(self.speed.get())
        self.player.on_progress = lambda pos, dur: self.events.put(("progress", pos, dur))
        self.player.on_chord = lambda keys: self.events.put(
            ("chord", [k.char for k in keys if k.modifier != CTRL]))
        song = self.song
        self.thread = threading.Thread(
            target=lambda: self.events.put(("done", self.player.play(song))), daemon=True)
        self.thread.start()
        self.pause_btn.config(text="⏸ Pause")
        self.set_status("Playing…  " + self.hotkey_note)

    def toggle_pause(self):
        if not self.is_playing():
            return
        if self.player.paused:
            # Resuming from the button: give time to click back into the game.
            self._resume_countdown(self.countdown.get())
        else:
            self.player.pause()
            self.pause_btn.config(text="▶ Resume")
            self.set_status("Paused.")

    def _resume_countdown(self, n):
        if n > 0:
            self.set_status(f"Click into Roblox! Resuming in {n}…")
            self._countdown_job = self.root.after(1000, self._resume_countdown, n - 1)
            return
        self._countdown_job = None
        self._load_gen = 0
        self.player.resume()
        self.pause_btn.config(text="⏸ Pause")
        self.set_status("Playing…")

    def stop(self):
        if self._countdown_job:
            self.root.after_cancel(self._countdown_job)
            self._countdown_job = None
        self._load_gen = 0
        if self.player:
            self.player.stop()
        self.piano.clear()
        self.pause_btn.config(text="⏸ Pause")
        self.set_status("Stopped.")

    def set_status(self, text):
        self.status.config(text=text)

    # -- event pump (worker threads -> Tk) ---------------------------------------
    def poll(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0] if isinstance(ev, tuple) else ev
                if kind == "progress":
                    _, pos, dur = ev
                    self.progress["value"] = pos / dur if dur else 0
                    self.time_lbl.config(text=f"{fmt_time(pos)} / {fmt_time(dur)}")
                elif kind == "loaded":
                    if ev[1] == self._load_gen:
                        self._loaded(ev[2], ev[3])
                elif kind == "load_error":
                    if ev[1] == self._load_gen:
                        self.info.config(text="Could not load the file.")
                        self.set_status("")
                        messagebox.showerror("Could not load", f"{ev[2]}\n\n{ev[3]}")
                elif kind == "downloaded":
                    ev[1].destroy()
                    self._add_and_load(ev[2])
                elif kind == "login_required":
                    ev[1].destroy()
                    if messagebox.askyesno("Download it with your account", str(ev[2]) +
                                           "\n\nOpen the page in your browser now?"):
                        webbrowser.open(ev[2].url)
                elif kind == "download_error":
                    _, win, msg, btn, text = ev
                    if win.winfo_exists():
                        msg.config(text=text, foreground="#b00020", wraplength=480)
                        btn.state(["!disabled"])
                elif kind == "status":
                    self.set_status(ev[1])
                elif kind == "chord":
                    self.piano.flash(ev[1])
                elif kind == "done":
                    if ev[1]:
                        self.progress["value"] = 1.0
                        self.set_status("Finished.")
                elif kind == "kb_ready":
                    pass
                elif kind == "kb_error":
                    messagebox.showerror("Keyboard", ev[1])
                elif kind == "hk_toggle":
                    if self.is_playing():
                        if self.player.paused:
                            self.player.resume()  # already in the game: no countdown
                            self.pause_btn.config(text="⏸ Pause")
                            self.set_status("Playing…")
                        else:
                            self.toggle_pause()
                    else:
                        self.play(countdown=False)
                elif kind == "hk_stop":
                    self.stop()
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def quit(self):
        self.stop()
        self.hotkeys.stop()
        if self.thread:
            self.thread.join(timeout=1)
        if self.kb:
            self.kb.close()
        self.root.destroy()


def main(dry_run: bool = False):
    root = tk.Tk()
    App(root, dry_run=dry_run)
    root.mainloop()
    return 0
