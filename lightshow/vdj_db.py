"""Tempo and first beat of every track, read from VirtualDJ's database.xml (read only).

<Scan Bpm="..."> holds seconds per beat; <Poi Type="beatgrid" Pos="..."> is the
first beat in seconds. Paths are matched like vdj_follow.same_track: case and
slashes do not matter, and VirtualDJ sends at most 120 characters of a path.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from functools import lru_cache
import re
import xml.etree.ElementTree as ET

from .grid import Grid

PATH_CHARS = 120


def _norm(path: str) -> str:
    return path.replace("/", "\\").strip().lower()


@dataclass
class Track:
    grid: Grid
    length_s: float = 0.0
    breaks: list = field(default_factory=list)      # [(start_s, end_s or None)] from "Break n" / "End Break n"
    path: str = ""                                   # the path as VirtualDJ stores it (original case)


def load_tracks(path: Path) -> dict[str, Track]:
    """Every scanned track: beat grid, length and VirtualDJ's own break markers."""
    path = Path(path)
    if not path.is_file():
        return {}
    tracks: dict[str, Track] = {}
    with path.open("rb") as stream:                       # opened for reading only
        for _, song in ET.iterparse(stream):
            if song.tag != "Song":
                continue
            scan = song.find("Scan")
            try:
                seconds_per_beat = float(scan.get("Bpm")) if scan is not None else 0.0
            except (TypeError, ValueError):
                seconds_per_beat = 0.0
            if seconds_per_beat > 0 and song.get("FilePath"):
                first, starts, ends = 0.0, {}, {}
                for poi in song.iter("Poi"):
                    kind, name = poi.get("Type"), poi.get("Name") or ""
                    try:
                        pos = float(poi.get("Pos") or 0.0)
                    except ValueError:
                        continue
                    if kind == "beatgrid":
                        first = pos
                    elif kind == "remix" and name.startswith("End Break "):
                        ends[name[len("End Break "):]] = pos
                    elif kind == "remix" and name.startswith("Break "):
                        starts[name[len("Break "):]] = pos
                infos = song.find("Infos")
                try:
                    length = float(infos.get("SongLength") or 0.0) if infos is not None else 0.0
                except ValueError:
                    length = 0.0
                breaks = sorted((t, ends.get(n)) for n, t in starts.items())
                tracks[_norm(song.get("FilePath"))] = Track(Grid(bpm=60.0 / seconds_per_beat, first_beat=first),
                                                             length, breaks, song.get("FilePath"))
            song.clear()
    return tracks


def load_grids(path: Path) -> dict[str, Grid]:
    return {key: track.grid for key, track in load_tracks(path).items()}


_FOUND: dict = {}          # what a received path turned out to be: find runs on every frame of the lights


def find(grids: dict[str, Grid], received: str | None) -> Grid | None:
    if not received:
        return None
    key = _norm(received)
    if key in grids:
        return grids[key]
    memo = (id(grids), len(grids), received)
    if memo not in _FOUND:
        if len(_FOUND) > 2000:
            _FOUND.clear()
        _FOUND[memo] = _search(grids, received, key)
    return _FOUND[memo]


def _search(grids: dict, received: str, key: str):
    from .vdj_follow import same_track
    # Cut at 120 characters (a space there arrives as 119), letters with marks folded, dropped or replaced.
    for path, grid in grids.items():
        if same_track(received, path):
            return grid
    # VirtualDJ sends the path as ASCII; a letter like "ł" may arrive as 0-3 other characters (whole paths only).
    if len(received) < PATH_CHARS:
        for path, grid in grids.items():
            if not path.isascii() and _compiled(path).fullmatch(key):
                return grid
    return None


@lru_cache(maxsize=4096)
def _compiled(path: str):
    return re.compile("".join(re.escape(ch) if ch.isascii() else ".{0,3}" for ch in path), re.S)
