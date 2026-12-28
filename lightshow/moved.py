"""The owner's work outlives his files: a show finds its track again after the track was moved or renamed, and once a day
all shows are put aside in one zip.

A show is kept under its track's path. At the start of the program every show's track is looked for; one that is gone from
a disk that is there is matched to the same file somewhere else in the VirtualDJ databases, and the show is copied for the
new path. Only a copy: the old show stays, nothing that is already there is written over, and when two tracks fit, none is taken.
"""

from __future__ import annotations

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import zipfile

from .analysis import track_slug
from .show import patient
from .vdj_db import _norm

KEPT = 30                       # daily zips
SAMPLE = 64 * 1024              # bytes from the middle of a file: enough to tell two tracks of the same size apart


def _name(path: str) -> str:
    return _norm(path).rsplit("\\", 1)[-1]


def _tail(path: str) -> str:
    """The path without its drive: a disk may come back under another letter."""
    return os.path.splitdrive(_norm(path))[1]


def _there(path: str) -> bool:
    """Is the disk this path is on connected? An unplugged one means "away", not "moved"."""
    drive = os.path.splitdrive(path)[0]
    return bool(drive) and Path(drive + "\\").exists()


def _seen(path: str) -> dict | None:
    """What tells this file from others; None: it cannot be read."""
    try:
        with open(path, "rb") as file:
            size = os.fstat(file.fileno()).st_size
            file.seek(max(0, size // 2))
            return {"path": path, "size": size, "sample": hashlib.sha1(file.read(SAMPLE)).hexdigest()}
    except OSError:
        return None


def _read(file: Path) -> dict | None:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _bytes(data) -> bytes:
    return (json.dumps(data, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def _write(file: Path, data) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    part = file.with_name(file.name + ".tmp")
    part.write_bytes(_bytes(data))
    patient(os.replace, part, file)


def _sizes():
    """path -> size of the file, None without one; every file is asked about once in a start."""
    asked: dict[str, int | None] = {}

    def size(path: str) -> int | None:
        if path not in asked:
            try:
                asked[path] = os.path.getsize(path) if os.path.isfile(path) else None
            except OSError:
                asked[path] = None
        return asked[path]
    return size


def _match(old: str, known: dict | None, show: dict, tracks: dict, size) -> str | None:
    """The one track that is this file somewhere else, or None."""
    others = [t for key, t in tracks.items() if t.path and key != _norm(old)]
    same_name = [t for t in others if _name(t.path) == _name(old) and size(t.path) is not None]
    if known:
        same = lambda t: (seen := _seen(t.path)) and (seen["size"], seen["sample"]) == (known["size"], known["sample"])
        found = [t for t in same_name if size(t.path) == known["size"] and same(t)]
        if not found and _there(old):                  # renamed: the same music under another name
            found = [t for t in others if size(t.path) == known["size"] and same(t)]
        if found:
            return found[0].path if len(found) == 1 else None
    # Never seen here, or its tags were changed since: the same name and exactly the same beat grid.
    grid = lambda t: abs(t.grid.bpm - show["bpm"]) < 0.02 and abs(t.grid.first_beat - show["first_beat"]) < 0.02
    found = [t for t in same_name if grid(t)]
    return found[0].path if len(found) == 1 else None


def _for_path(data: dict, new: str) -> dict:
    """The same show, note or list of parts, about the new path."""
    data = dict(data)
    if isinstance(data.get("track"), dict):
        data["track"] = data["track"] | {"path": new}
    elif isinstance(data.get("track"), str):
        data["track"] = new
    if "path" in data:                                 # a note of undecided changes holds the files as they were
        data["path"] = new
        for key in ("show", "sections"):
            if isinstance(data.get(key), str):
                data[key] = json.dumps(_for_path(json.loads(data[key]), new), indent=1, ensure_ascii=False) + "\n"
        if isinstance(data.get("plain"), dict):
            data["plain"] = _for_path(data["plain"], new)
    return data


def reunite(shows_dir: Path, analysis_dir: Path, tracks: dict) -> list[tuple[str, str]]:
    """Copies the shows of moved tracks to where the tracks are now. Returns [(old path, new path)]."""
    shows_dir, analysis_dir = Path(shows_dir), Path(analysis_dir)
    index_file = shows_dir.parent / "gdzie-utwory.json"      # what every track with a show looked like when last seen
    index, changed, moved, size = _read(index_file) or {}, False, [], _sizes()
    files = shows_dir.glob("*.json") if shows_dir.is_dir() else []
    for file in sorted(files, key=lambda f: f.stat().st_mtime, reverse=True):      # of a track moved twice, the latest work
        slug = file.name.split(".", 1)[0]
        if file.name not in (f"{slug}.json", f"{slug}.proposal.json") or file.name.endswith(".proposal.json") and (shows_dir / f"{slug}.json").is_file():
            continue
        show = _read(file)
        path = ((show or {}).get("track") or {}).get("path") if isinstance((show or {}).get("track"), dict) else None
        if not isinstance(path, str) or track_slug(path) != slug or not all(isinstance(show.get(k), (int, float)) for k in ("bpm", "first_beat")):
            continue
        known = index.get(slug)
        if not isinstance(known, dict) or not {"size", "sample"} <= set(known):
            known = None
        if os.path.isfile(path):
            stat = os.stat(path)
            if not known or (known["size"], known.get("when")) != (stat.st_size, int(stat.st_mtime)):
                if seen := _seen(path):
                    index[slug], changed = seen | {"when": int(stat.st_mtime)}, True
            continue
        if not _there(path):                           # the disk is away; only the same place under another letter counts
            near = {k: t for k, t in tracks.items() if t.path and _tail(t.path) == _tail(path)}
            new = _match(path, known, show, near, size) if near else None
        else:
            new = _match(path, known, show, tracks, size)
        if new is None:
            continue
        there = track_slug(new)
        pairs = [(shows_dir / f"{slug}{end}", shows_dir / f"{there}{end}") for end in (".json", ".proposal.json", ".bak.json")]
        pairs += [(shows_dir / "przed" / f"{slug}.json", shows_dir / "przed" / f"{there}.json"),
                  (analysis_dir / f"{slug}.sections.json", analysis_dir / f"{there}.sections.json")]
        if any(target.exists() for _, target in pairs):          # he works on it there already: his, not to be mixed
            continue
        # The show itself comes last: when something fails on the way, the next start does it again from the beginning.
        done = []
        try:
            saved = shows_dir / f"{slug}.json"
            base = {hashlib.sha1(saved.read_bytes()).hexdigest(): hashlib.sha1(_bytes(_for_path(show, new))).hexdigest()} if saved.is_file() else {}
            for source, target in reversed(pairs):
                if source.is_file():
                    data = _for_path(json.loads(source.read_text(encoding="utf-8")), new)
                    of = data["track"].get("proposal") if isinstance(data.get("track"), dict) else None
                    if isinstance(of, dict) and of.get("base") in base:          # a proposal knows the show it was made for
                        data["track"]["proposal"] = of | {"base": base[of["base"]]}
                    _write(target, data)
                    done.append(target)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            for target in done:
                target.unlink(missing_ok=True)
            continue
        moved.append((path, new))
    if changed:
        _write(index_file, index)
    return moved


def put_aside(out: Path, shows_dir: Path, analysis_dir: Path, today: date | None = None) -> Path | None:
    """Today's zip of everything made by hand, when it differs from the last one. Returns the new zip."""
    folder, out = Path(out) / "kopie", Path(out)
    target = folder / f"pokazy-{(today or date.today()).isoformat()}.zip"
    if target.is_file():
        return None
    files = {f"shows/tracks/{f.relative_to(shows_dir).as_posix()}": f for f in Path(shows_dir).rglob("*.json")}
    files |= {f"analysis/{f.name}": f for f in Path(analysis_dir).glob("*.sections.json")}
    files |= {f.name: f for f in out.glob("*.json")}
    files |= {f"shows/{f.name}": f for f in (out / "shows").glob("*.json")}
    if not any(name.startswith("shows/tracks/") for name in files):
        return None
    content = {name: file.read_bytes() for name, file in sorted(files.items())}
    mark = hashlib.sha1(b"".join(name.encode() + hashlib.sha1(data).digest() for name, data in content.items())).hexdigest().encode()
    before = sorted(folder.glob("pokazy-????-??-??.zip"))
    if before:
        try:
            with zipfile.ZipFile(before[-1]) as last:
                if last.comment == mark:
                    return None
        except (OSError, zipfile.BadZipFile):
            pass
    folder.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".tmp")
    with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as made:
        for name, data in content.items():
            made.writestr(name, data)
        made.comment = mark
    os.replace(part, target)
    for old in sorted(folder.glob("pokazy-????-??-??.zip"))[:-KEPT]:
        old.unlink(missing_ok=True)
    return target


def look_after(out: Path, shows_dir: Path, analysis_dir: Path, tracks: dict, say=print) -> list[str]:
    """At the start of the program. Whatever goes wrong here, the program starts all the same. Returns the tracks that got
    their show back."""
    found = []
    try:
        put_aside(out, shows_dir, analysis_dir)
    except Exception as error:                         # noqa: BLE001
        say(f"UWAGA: nie udało się zrobić dzisiejszej kopii pokazów ({error}).")
    try:
        for old, new in reunite(shows_dir, analysis_dir, tracks):
            found.append(new)
            say(f"Pokaz „{Path(new).stem}” idzie za utworem: {old} → {new}")
    except Exception as error:                         # noqa: BLE001
        say(f"UWAGA: nie udało się poszukać przeniesionych utworów ({error}).")
    return found
