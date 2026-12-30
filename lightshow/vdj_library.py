"""The VirtualDJ library as the editor shows it: every track of VirtualDJ's databases with what VirtualDJ knows
about it (tags, how often and when it was played, when it was added), plus its playlists and play history.

Everything here only reads VirtualDJ's files. VirtualDJ keeps a database on every drive with music (its VirtualDJ folder) and
one among the user's own files; which ones to read is said in the settings, and the made-up example track has one too.
A track in both counts once: the copy with a beat grid wins, else the first database.
"""

from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
import xml.etree.ElementTree as ET

from .analysis import track_slug
from .settings import VIRTUALDJ
from .vdj_db import _norm

_PATH = re.compile(r"^([A-Za-z]:[\\/]|\\\\|/)")


def databases() -> list[Path]:
    """Where the tracks come from, the first one counts first: the settings' databases, then the example's."""
    from .example import DATABASE
    return [*(Path(p) for p in VIRTUALDJ["databases"]), DATABASE]


def folder() -> Path | None:
    """VirtualDJ's folder with Playlists and History, if the settings name one."""
    return Path(VIRTUALDJ["folder"]) if VIRTUALDJ["folder"] else None


def _float(value) -> float | None:
    """A number from the database, or None (missing, text, nan, inf)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int(value) -> int | None:
    number = _float(value)
    return None if number is None else int(number)


def _row(song) -> dict | None:
    path = song.get("FilePath")
    if not path:
        return None
    tags, infos, scan = song.find("Tags"), song.find("Infos"), song.find("Scan")
    tag = lambda k: (tags.get(k) or "").strip() if tags is not None else ""
    info = lambda k: infos.get(k) if infos is not None else None
    artist, title = tag("Author"), tag("Title")
    if not (artist and title):                       # no tags: "Artist - Title.mp3"
        stem = Path(path.replace("\\", "/")).stem
        a, sep, t = stem.partition(" - ")
        artist, title = (a.strip(), t.strip()) if sep else ("", stem)
    remix = tag("Remix")
    if remix and remix.lower() not in title.lower():
        title = f"{title} ({remix})"
    spb = _float(scan.get("Bpm")) if scan is not None else None
    has_grid = bool(spb and spb > 0)
    return {"path": path, "artist": artist, "title": title,
            "bpm": round(60.0 / spb, 1) if has_grid else None,
            "key": (scan.get("Key") if scan is not None else None) or tag("Key") or None,
            "length_s": _float(info("SongLength")), "genre": tag("Genre") or None, "year": tag("Year") or None,
            "first_seen": _int(info("FirstSeen")), "play_count": _int(info("PlayCount")) or 0,
            "last_play": _int(info("LastPlay")), "has_grid": has_grid}


def load_library(db_paths: list[Path]) -> list[dict]:
    """One row per track across the databases (read only)."""
    rows: dict[str, dict] = {}
    for db in db_paths:
        db = Path(db)
        if not db.is_file():
            continue
        with db.open("rb") as stream:                # opened for reading only
            for _, song in ET.iterparse(stream):
                if song.tag != "Song":
                    continue
                row = _row(song)
                song.clear()
                if row is None:
                    continue
                key = _norm(row["path"])
                if key not in rows or (row["has_grid"] and not rows[key]["has_grid"]):
                    rows[key] = row
    return list(rows.values())


def list_names(folder: Path, newest_first: bool = False) -> list[str]:
    """Names of the .m3u lists in a VirtualDJ folder (Playlists, History), subfolders too: VirtualDJ keeps
    older history in year folders ("2025/2025-06-14"). Sorted by the file's own name (a date in History)."""
    folder = Path(folder)
    if not folder.is_dir():
        return []
    names = [p.relative_to(folder).with_suffix("").as_posix() for p in folder.rglob("*.m3u") if p.is_file()]
    return sorted(names, key=lambda n: (n.rsplit("/", 1)[-1], n), reverse=newest_first)


def read_list(folder: Path, name: str) -> list[str]:
    """Track paths of one list. The name must be one of list_names(folder): nothing else is ever opened."""
    if name not in list_names(folder):
        raise ValueError(f"nie ma listy „{name}”")
    return _paths(folder, name)


def _paths(folder: Path, name: str) -> list[str]:
    text = (Path(folder) / f"{name}.m3u").read_text(encoding="utf-8-sig", errors="replace")
    # A path starts with a drive, a share or a slash; anything else is the rest of a #EXTVDJ tag broken over lines.
    return [line.strip() for line in text.splitlines() if _PATH.match(line.strip())]


def last_sessions(folder: Path, count: int = 10) -> list[dict]:
    """The newest History days on which something was played: [{"name", "paths"}], newest first."""
    out = []
    for name in list_names(folder, newest_first=True):
        try:
            paths = _paths(folder, name)
        except OSError:                 # VirtualDJ moved it to a year folder just now
            continue
        if paths:
            out.append({"name": name, "paths": paths})
            if len(out) == count:
                break
    return out


def gone():
    """path -> is its file missing? Every folder is read once: asking about 2400 files one by one takes a second."""
    folders: dict[str, set[str]] = {}

    def check(path: str) -> bool:
        folder, name = os.path.split(path.replace("/", "\\").lower())
        if folder not in folders:
            try:
                folders[folder] = {n.lower() for n in os.listdir(folder)}
            except OSError:                           # the folder or its whole disk is not there
                folders[folder] = set()
        return name not in folders[folder]
    return check


def show_status(path: str, shows_dir: Path, has_grid: bool) -> str:
    """nagrany: a saved show with your passes; zapisany: saved without passes; wygenerowany: none saved yet,
    but the program can make one (beat grid known); brak: it cannot."""
    return show_info(path, shows_dir, has_grid)["show"]


def show_info(path: str, shows_dir: Path, has_grid: bool) -> dict:
    """Saved show's status and its last save time, separate from the music file and tags."""
    saved = Path(shows_dir) / f"{track_slug(path)}.json"
    try:
        with saved.open(encoding="utf-8") as file:
            edited = os.fstat(file.fileno()).st_mtime
            try:
                items = json.load(file).get("items", [])
            except (OSError, ValueError, AttributeError):
                items = []
    except OSError:
        return {"show": "wygenerowany" if has_grid else "brak", "show_edited_at": None}
    return {"show": "nagrany" if any(i.get("layer") == "reczne" for i in items) else "zapisany",
            "show_edited_at": edited}
