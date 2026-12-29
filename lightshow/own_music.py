"""Music from plain folders, without VirtualDJ: every file is listened to once for its tempo and first bar (tempo.py).

What was heard, and the owner's corrections, are kept in `muzyka.json` in the data folder; `muzyka.xml` beside it says the
same the way VirtualDJ's database does, so the library, the shows and everything else find these tracks like any other.
A track VirtualDJ knows keeps VirtualDJ's grid. Listening goes on in another process at low priority, one file at a time:
the lights never wait for it. The music itself is only read.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from xml.sax.saxutils import quoteattr

from .grid import Grid
from .show import patient
from .vdj_db import Track, _norm

KINDS = (".mp3", ".wav", ".flac", ".aif", ".aiff", ".ogg")
FIXES = ("half", "beat", "double", "halve")
SURE = 0.15                          # under this the first beat of the bar is a guess


def files(folders) -> list[str]:
    found = {}
    for folder in folders:
        for at, _, names in os.walk(folder, onerror=lambda _: None):
            for name in names:
                if name.lower().endswith(KINDS) and not name.startswith("._"):
                    path = os.path.join(at, name)
                    found.setdefault(_norm(path), path)
    return [found[key] for key in sorted(found)]


def _announce(message: str) -> None:
    try:
        print(message)
    except UnicodeEncodeError as error:
        print(message.encode(error.encoding, errors="replace").decode(error.encoding))


class OwnMusic:
    def __init__(self, data: Path, folders, changed=lambda: None, say=_announce):
        """`changed`: called (from the listening thread) whenever a track was added or corrected."""
        self.file, self.database, self.folders = Path(data) / "muzyka.json", Path(data) / "muzyka.xml", [str(f) for f in folders]
        self.changed, self.say, self.lock = changed, say, threading.RLock()
        self.known: dict[str, dict] = {}
        self.left = 0                                     # files still to be listened to
        self._quit, self._child = threading.Event(), None
        self._running, self._rescan = False, False
        self._elsewhere: set[str] = set()
        self._error = None
        try:
            data_ = json.loads(self.file.read_text(encoding="utf-8"))
            self.known = {k: v for k, v in data_.items() if isinstance(v, dict) and {"path", "size", "bpm", "first_beat"} <= set(v)}
        except (OSError, ValueError, AttributeError):
            pass

    # ---- what is known
    def tracks(self) -> dict[str, Track]:
        with self.lock:
            return {key: Track(Grid(bpm=t["bpm"], first_beat=t["first_beat"]), t["length_s"], [], t["path"])
                    for key, t in self.known.items() if t["bpm"] and os.path.isfile(t["path"])}

    def about(self, path: str) -> dict | None:
        """For the editor: was this grid heard by us, and how far to trust it."""
        with self.lock:
            t = self.known.get(_norm(path))
            return {"steady": t["steady"], "sure": t["sure"] >= SURE or t.get("fixed", False)} if t and t["bpm"] else None

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        rows = "".join(
            f' <Song FilePath={quoteattr(t["path"])} FileSize="{t["size"]}">\n  <Infos SongLength="{t["length_s"]:.3f}" />\n'
            f'  <Scan Bpm="{60 / t["bpm"]:.9f}" />\n  <Poi Pos="{t["first_beat"]:.4f}" Type="beatgrid" />\n </Song>\n'
            for t in self.known.values() if t["bpm"])
        for file, text in ((self.file, json.dumps(self.known, indent=1, ensure_ascii=False) + "\n"),
                           (self.database, f'<?xml version="1.0" encoding="UTF-8"?>\n<VirtualDJ_Database Version="2024">\n{rows}</VirtualDJ_Database>\n')):
            part = file.with_name(file.name + ".tmp")
            part.write_text(text, encoding="utf-8")
            patient(os.replace, part, file)

    # ---- the owner knows better
    def fix(self, path: str, how: str) -> Grid:
        """half: the grid sits on the off-beat; beat: the bar begins a beat later; double, halve: the tempo is twice off."""
        with self.lock:
            t = self.known.get(_norm(path))
            if t is None or not t["bpm"]:
                raise ValueError("rytm tego utworu pochodzi z VirtualDJ: popraw go tam")
            if how not in FIXES:
                raise ValueError(f"poprawka to jedno z: {', '.join(FIXES)}")
            bpm, beat = t["bpm"], 60.0 / t["bpm"]
            if how in ("double", "halve"):
                bpm = bpm * 2 if how == "double" else bpm / 2
                if not 40 <= bpm <= 250:
                    raise ValueError("tempo od 40 do 250 uderzeń na minutę")
            first = t["first_beat"] + {"half": beat / 2, "beat": beat}.get(how, 0.0)
            t["bpm"], t["first_beat"], t["fixed"] = bpm, round(first % (240.0 / bpm), 4), True
            self._save()
            return Grid(bpm=t["bpm"], first_beat=t["first_beat"])

    # ---- listening
    def start(self, elsewhere=()) -> "OwnMusic":
        """`elsewhere`: tracks (as in vdj_db) that have a grid from VirtualDJ already."""
        with self.lock:
            self._elsewhere = set(elsewhere)
            self._scan()
        return self

    def add_folder(self, folder: Path) -> None:
        with self.lock:
            if all(_norm(os.path.normpath(known)) != _norm(str(folder)) for known in self.folders):
                self.folders.append(str(folder))
            self._scan()

    def status(self) -> dict:
        with self.lock:
            return {"scanning": self._running, "left": self.left, "error": self._error}

    def _scan(self) -> None:
        """Under self.lock. Let concurrent additions finish on the same worker."""
        self._rescan, self._error = True, None
        if not self._running and not self._quit.is_set():
            self._running = True
            threading.Thread(target=self._work_pending, daemon=True, name="muzyka").start()

    def _work_pending(self) -> None:
        while True:
            with self.lock:
                if self._quit.is_set() or not self._rescan:
                    self._running = False
                    return
                self._rescan = False
                elsewhere = self._elsewhere
            self._work(elsewhere)

    def stop(self) -> None:
        self._quit.set()
        with self.lock:
            if self._child is not None and self._child.poll() is None:
                self._child.terminate()

    def _todo(self, elsewhere: set) -> list[str]:
        out = []
        with self.lock:
            folders = self.folders[:]
            sizes = {key: t["size"] for key, t in self.known.items()}
        for path in files(folders):
            if _norm(path) in elsewhere:
                continue
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            if sizes.get(_norm(path)) != size:
                out.append(path)
        return out

    def _work(self, elsewhere: set) -> None:
        try:
            todo = self._todo(elsewhere)
            with self.lock:
                self.left = len(todo)
            if not todo or self._quit.is_set():
                return
            self.say(f"Słucham utworów z Twoich folderów: {len(todo)}. Kolejne pojawiają się w bibliotece Edycji.")
            quiet = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            with subprocess.Popen([sys.executable, "-m", "lightshow.own_music"], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                  creationflags=quiet, cwd=Path(__file__).resolve().parent.parent) as child:
                with self.lock:
                    self._child = child
                for path in todo:
                    if self._quit.is_set():
                        break
                    child.stdin.write(json.dumps(path) + "\n")
                    child.stdin.flush()
                    answer = child.stdout.readline()
                    if not answer:
                        raise OSError("proces odczytujący utwory zakończył się przedwcześnie")
                    with self.lock:
                        self.known[_norm(path)] = json.loads(answer)
                        self._save()
                        self.left -= 1
                    self.changed()
                child.stdin.close()
        except (OSError, ValueError) as error:
            if not self._quit.is_set():
                message = f"Analiza muzyki przerwana ({error}). Dodaj folder ponownie, żeby wznowić."
                with self.lock:
                    self._error = message
                self.say(message)
        finally:
            with self.lock:
                self.left = 0
                self._child = None


def _listen(path: str) -> dict:
    from .tempo import hear
    out = {"path": path, "size": 0, "bpm": 0, "first_beat": 0.0, "length_s": 0.0, "steady": True, "sure": 0.0}
    try:
        out["size"] = os.path.getsize(path)
        heard = hear(path)
    except (OSError, ValueError, MemoryError) as error:
        return out | {"why": str(error)}                   # remembered too, so that it is not tried at every start
    return out | {"bpm": heard.bpm, "first_beat": heard.first_beat, "length_s": round(heard.length_s, 3), "steady": bool(heard.steady), "sure": round(heard.sure, 3)}


def main() -> None:
    """The listening process: a path in a line in, what was heard in a line out; ends when the program does."""
    for line in sys.stdin:
        print(json.dumps(_listen(json.loads(line))), flush=True)


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")
    main()
