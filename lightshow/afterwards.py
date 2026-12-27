"""The home lamps go back to what they showed before the show, however the program ends.

Windows gives a closed program about five seconds, and a killed one none. So what Hue, Hexa and Glide showed before is
kept in a file from the first moment (Keep), and a small helper without a window waits for the program's end and puts
back whatever it did not manage itself: `python -m lightshow.afterwards <process id> <file>`.
The strips' state is kept by Home Assistant; for them the helper only calls its "stop".
"""

from __future__ import annotations

import datetime as dt
import json
import os
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import threading
import time

STRIPS = "Listwy"
OLD_S = 12 * 3600         # an older note says nothing about how the lamps should be now


class Keep:
    def __init__(self, path: Path):
        self.path, self._lock = Path(path), threading.Lock()

    @contextmanager
    def _alone(self):
        """One program at a time changes the note: the old show's helper and the new show may meet here."""
        import msvcrt
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, open(self.path.with_suffix(".lock"), "a+b") as gate:
            for attempt in range(100):
                try:
                    gate.seek(0)
                    msvcrt.locking(gate.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    time.sleep(0.05)
            try:
                yield
            finally:
                try:
                    gate.seek(0)
                    msvcrt.locking(gate.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass

    def read(self) -> dict:
        """name -> {"pid": who noted it, "was": what the lamps showed}"""
        try:
            noted = json.loads(_patiently(lambda: self.path.read_text(encoding="utf-8")))
            return noted if isinstance(noted, dict) else {}
        except (OSError, ValueError):
            return {}

    def _write(self, noted: dict) -> None:
        if not noted:
            _patiently(lambda: self.path.unlink(missing_ok=True))
            return
        part = self.path.with_suffix(".tmp")
        part.write_text(json.dumps(noted, ensure_ascii=False), encoding="utf-8")
        _patiently(lambda: part.replace(self.path))

    def put(self, name: str, was, pid: int | None = None) -> None:
        with self._alone():
            self._write(self.read() | {name: {"pid": pid or os.getpid(), "was": was}})

    def drop(self, name: str, pid: int | None = None, rest=None) -> None:
        """Done with these lamps, but for the `rest`. `pid`: only when it is still that program's note."""
        with self._alone():
            noted = self.read()
            if name in noted and (pid is None or noted[name].get("pid") == pid):
                if rest:
                    noted[name]["was"] = rest
                else:
                    del noted[name]
                self._write(noted)

    def gave_up(self, pid: int | None) -> None:
        """The helper is done trying: the next show need not wait for it."""
        with self._alone():
            noted = self.read()
            if mine := _ours(noted, pid):
                self._write(noted | {name: note | {"gave_up": True} for name, note in mine.items()})

    def fresh(self, pid: int) -> None:
        """The program still runs: a note grows old from its end, not from its start."""
        if _ours(self.read(), pid):
            try:
                os.utime(self.path)
            except OSError:
                pass

    def left(self, name: str, wait: float = 12.0, quit: threading.Event | None = None):
        """What the last run left behind, after giving its helper time to finish; None: nothing."""
        try:
            if time.time() - self.path.stat().st_mtime > OLD_S:
                return None
        except OSError:
            return None
        until = time.monotonic() + wait
        while (note := self.read().get(name)) is not None and not note.get("gave_up") and time.monotonic() < until and not (quit and quit.is_set()):
            time.sleep(0.2)
        return note.get("was") if note else None


def _patiently(what):
    """Windows refuses a file for the blink in which another program reads or replaces it."""
    for _ in range(100):
        try:
            return what()
        except PermissionError:
            time.sleep(0.01)
    return what()


def _ours(noted: dict, pid: int | None) -> dict:
    return {k: v for k, v in noted.items() if pid is None or v.get("pid") == pid}


def give_back(keep: Keep, make_out, stop_strips, say=print, tries: int = 6, pid: int | None = None) -> bool:
    """Put back everything still noted; True when nothing is left. `pid`: only what that program noted: a
    helper that was late must not touch the next show."""
    def one(name, job, rest=lambda: None):
        if (note := _ours(keep.read(), pid).get(name)) is None:       # the next show took it over a moment ago
            return
        try:
            job(note["was"])
            keep.drop(name, pid)
            say(f"{name}: oddane.")
        except (Exception, SystemExit) as error:       # noqa: BLE001 — a missing key is a SystemExit; the other lamps still go back
            say(f"{name}: {error!r}")
            keep.drop(name, pid, rest() or note["was"])

    for attempt in range(tries):
        noted = _ours(keep.read(), pid)
        if not noted:
            return True
        if attempt:
            time.sleep(2 ** (attempt - 1))             # a lamp or a router may need half a minute to come back
        jobs = [(STRIPS, lambda _: stop_strips())] if STRIPS in noted else []
        try:
            jobs += [(part.name, part.back, lambda part=part: getattr(part, "was", None))
                     for part in (make_out().parts if set(noted) - {STRIPS} else ()) if part.name in noted]
        except Exception as error:                     # noqa: BLE001 — the strips still go back
            say(f"Hue i Govee: {error!r}")
        threads = [threading.Thread(target=one, args=job) for job in jobs]      # Home Assistant may take half a minute: nobody waits for it
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    if not _ours(keep.read(), pid):
        return True
    keep.gave_up(pid)
    return False


def wait_for_end(pid: int, alive=lambda: None, every_s: float = 600.0) -> None:
    """`alive` is called every so often while the program runs."""
    import ctypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    if handle:
        while kernel.WaitForSingleObject(ctypes.c_void_p(handle), int(1000 * every_s)) == 0x102:      # not yet
            alive()
        kernel.CloseHandle(ctypes.c_void_p(handle))


def watch(path: Path) -> None:
    """Start the helper, on its own: closing this program's window must not close it too."""
    python = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(python if python.is_file() else sys.executable), "-m", "lightshow.afterwards", str(os.getpid()), str(path)],
                     cwd=Path(__file__).resolve().parent.parent, close_fds=True, creationflags=0x00000008 | 0x00000200,     # detached, a group of its own
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(argv=None) -> None:
    pid, path = argv or sys.argv[1:]
    keep = Keep(Path(path))
    wait_for_end(int(pid), lambda: keep.fresh(int(pid)))
    if not keep.read():
        return
    from .settings import DATA, HOME, KEYS
    log = DATA / "powrot-swiatel.log"

    def say(text: str) -> None:
        with log.open("a", encoding="utf-8") as file:
            file.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} {text}\n")

    def make_out():
        from .home_out import HomeOut
        hue = KEYS / "hue.json"
        return HomeOut.make(HOME["lights"], json.loads(hue.read_text(encoding="utf-8")) if hue.is_file() else None, say)

    def stop_strips():
        from .ha import HaLights, load_key
        HaLights.stop_only(*load_key(KEYS / "ha.json"))
    if not give_back(keep, make_out, stop_strips, say, pid=int(pid)):
        say("Nie wszystkie światła wróciły.")


if __name__ == "__main__":
    main()
