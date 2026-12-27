"""A SoundSwitch show (.ssfile) read from the user's own project, as a fragment and blocks of ours. Reads only.

Which project, which venue in it and which of its lamps is which of ours is said in the settings file ("soundswitch");
without that nothing is read. Not made or approved by SoundSwitch: the file's layout was worked out from own shows.

What the file holds, per venue: for every lamp a brightness curve (times in ms, brightness as a 32-bit fraction), the
stretches where the lamp follows its own curve instead of its parent's, colours (from-to, fading) and head positions
by name; the last track is the parent of all. Strobe, lasers, fog and gobos are not carried over as they were: the
strobe comes back within our limits, the rest stays out.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import copy
import hashlib
import json
from pathlib import Path
import re
import struct

from . import fragments
from .analysis import Section, check_sections, track_slug
from .editor import DEFAULT_LANES
from .effects import COBS, PARS
from .flicker import calm
from .generate import remake
from .proposals import by_agent
from .settings import ROOM
from .show import STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS, Item

SOURCE = ROOM["soundswitch"]
PROJECT = SOURCE.get("project") or ""

MAGIC, MARK, ALL = bytes.fromhex("aaaa0955"), 0x80808080, 1
VENUE = SOURCE.get("venue") or "00" * 16                                              # its number: 32 hexadecimal digits
LAMPS = {key: tuple(numbers) for key, numbers in (SOURCE.get("lamps") or {}).items()}      # our lamp -> its lamps there (several cells of one: all of them)
CUES = {int(n): tuple(cue) for n, cue in (SOURCE.get("positions") or {}).items()}          # position's number -> (its name, our position)

NOWHERE = ("Środek", "center")                     # no position given there


class Reader:
    def __init__(self, data: bytes, at: int = 0):
        self.data, self.at = data, at

    def take(self, form: str) -> tuple:
        out = struct.unpack_from("<" + form, self.data, self.at)
        self.at += struct.calcsize("<" + form)
        return out

    def u(self) -> int:
        return self.take("I")[0]

    def mark(self) -> int:
        """The separator before a list; returns how many entries follow."""
        mark, _, count = self.take("III")
        if mark != MARK:
            raise ValueError(f"nieznany układ pliku w miejscu {self.at - 12}")
        return count

    def skip(self, size: int) -> None:
        """Over a list of entries of this size."""
        count = self.mark()
        self.at += size * count

    def points(self) -> list[tuple[int, float]]:
        out = []
        for _ in range(self.u()):
            kind, start, _, value, _ = self.take("IIIIB")
            if kind != 2:
                raise ValueError(f"nieznany punkt jasności w miejscu {self.at - 17}")
            out.append((start, value / 0xFFFFFFFF))
        return out

    def colors(self) -> list[tuple[int, int, str, str]]:
        hexed = lambda v: f"#{v & 0xFFFFFF:06x}"
        return [(r[3], r[4], hexed(r[5]), hexed(r[7])) for r in (self.take("9I") for _ in range(self.mark()))]

    def cues(self) -> list[tuple[int, int]]:
        mark, _, _, names = self.take("4I")
        if mark != MARK:
            raise ValueError("nieznany układ pliku: pozycje głów")
        self.at += 20 * names
        return [(r[2], r[4]) for r in (self.take("5I") for _ in range(self.u()))]


    def moves(self) -> list[tuple[int, int, int]]:
        """Head movement over a position: (from, to, number of the shape)."""
        mark, _, _, count = self.take("4I")
        if mark != MARK:
            raise ValueError("nieznany układ pliku: ruch głów")
        return [(q[11], q[12], q[14]) for q in (self.take("2I4d5B6I") for _ in range(count))]


def _lamp(r: Reader) -> tuple[int, dict]:
    key, *_ = r.take("5I")
    level = r.points()
    if r.u() != 0xFFFFFFFF:
        raise ValueError("nieznany układ pliku: zakresy lampy")
    r.take("2I")
    own = [(q[2], q[3]) for q in (r.take("4I") for _ in range(r.u()))]
    parent = r.u()
    color, cues = r.colors(), r.cues()
    r.skip(36)                                         # its own strobe
    r.skip(16)                                         # where it has its own positions
    r.moves()
    return key, {"level": level, "own": own, "parent": parent, "color": color, "cues": cues}


def parse(data: bytes, venue: str = VENUE) -> dict:
    """{"bpm", "first_ms", "lamps": {number: …}, "all": {level, color, cues, strobe, moves}} of one venue."""
    if data[:4] != MAGIC:
        raise ValueError("to nie jest pokaz SoundSwitcha (.ssfile)")
    r = Reader(data, 20)
    lamps = None
    for n in range(r.u()):
        if n:
            r.take("2I")
        r.u()
        guid = r.data[r.at:r.at + 16].hex(); r.at += 16
        r.u()
        found = dict(_lamp(r) for _ in range(r.u()))
        if guid == venue:
            lamps = found
    if lamps is None:
        raise ValueError("ten pokaz nie ma układu lamp wpisanego w ustawieniach")
    r.take("5I")
    first_ms, bpm = r.take("Id")
    # A few fields follow whose meaning is not known; the curve of all lamps starts with 4, 1, 1, 0, count, 2.
    found = re.compile(rb"\x04\x00\x00\x00\x01\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00\x00", re.S).search(data, r.at, r.at + 200)
    if not found or not 30 < bpm < 300:
        raise ValueError("nieznany układ pliku: ścieżka wszystkich lamp")
    r.at = found.end()
    level = r.points()
    r.at = data.index(MARK.to_bytes(4, "little"), r.at)
    color, cues = r.colors(), r.cues()
    strobe = [(q[3], q[4], q[5], q[6]) for q in (r.take("5Idd") for _ in range(r.mark()))]
    r.u()
    moves = r.moves()
    return {"bpm": bpm, "first_ms": first_ms, "lamps": lamps,
            "all": {"level": level, "color": color, "cues": cues, "strobe": strobe, "moves": moves}}


# ---------------------------------------------------------------- what each lamp really shows
def _value(points: list, at: float, before: bool = False) -> float:
    """The curve at a moment; on a jump the value after it (`before`: the one before it)."""
    times = [p[0] for p in points]
    k = (bisect_left if before else bisect_right)(times, at)
    if k == 0:
        return points[0][1] if points and before and times[0] == at else 0.0
    if k == len(points):
        return points[-1][1]
    (a, x), (b, y) = points[k - 1], points[k]
    return x + (y - x) * (at - a) / (b - a) if b > a else y


def _pieces(own: list, length: int) -> list[tuple[int, int, bool]]:
    """The song cut into stretches: (from, to, the lamp's own curve?)."""
    out, at = [], 0
    for a, b in sorted(own):
        a, b = max(a, at), min(b, length)
        if b <= a:
            continue
        if a > at:
            out.append((at, a, False))
        out.append((a, b, True)); at = b
    if at < length:
        out.append((at, length, False))
    return out


def _level(show: dict, number: int, length: int) -> list[tuple[float, float]]:
    if number == ALL or number not in show["lamps"]:
        return show["all"]["level"]
    lamp = show["lamps"][number]
    parent, out = None, []
    for a, b, own in _pieces(lamp["own"], length):
        if not own and parent is None:
            parent = _level(show, lamp["parent"], length)
        points = lamp["level"] if own else parent
        out += [(a, _value(points, a))] + [p for p in points if a < p[0] < b] + [(b, _value(points, b, before=True))]
    return out


def _color(show: dict, number: int) -> list[tuple]:
    """Its own colours, and the colours of all lamps wherever it has none."""
    lamp = show["lamps"].get(number)
    out = sorted(lamp["color"]) if lamp else []
    free, at = [], 0
    for a, b, *_ in out:
        if a > at:
            free.append((at, a))
        at = max(at, b)
    free.append((at, 1 << 31))
    from .effects import color
    def mix(x, y, f):
        return "#" + "".join(f"{round(255 * (p + (q - p) * f)):02x}" for p, q in zip(color(x), color(y)))
    for a, b, x, y in show["all"]["color"]:
        for lo, hi in free:
            s, e = max(a, lo), min(b, hi)
            if e > s:
                out.append((s, e, mix(x, y, (s - a) / (b - a)), mix(x, y, (e - a) / (b - a))))
    return sorted(out)


def _simple(points: list, tolerance: float = 0.004) -> list:
    """Without points that lie on the line between their neighbours."""
    out = []
    for p in points:
        while len(out) >= 2:
            (a, x), (b, y), (c, z) = out[-2], out[-1], p
            if c > a and abs(x + (z - x) * (b - a) / (c - a) - y) <= tolerance and not a == b and not b == c:
                out.pop()
            else:
                break
        if not out or out[-1] != p:
            out.append(p)
    return out


def to_fragment(show: dict, name: str, grid) -> dict:
    """The show as a fragment, on the bars of the track's beat grid (VirtualDJ's: the two programs may differ)."""
    bar = lambda ms: round(grid.bar_at(ms / 1000), 5)
    length = max([p[0] for l in (show["all"], *show["lamps"].values()) for p in l["level"]] + [1])
    lamps: dict[str, dict] = {}
    for key, numbers in LAMPS.items():
        curves = [_level(show, n, length) for n in numbers if n in show["lamps"]]
        if not curves:
            continue
        points = curves[0]
        if len(curves) > 1:                            # two cells of one lamp: the brighter one
            times = {p[0] for c in curves for p in c}
            for a, b in zip(sorted(times), sorted(times)[1:]):    # where the two change places
                x, y = _value(curves[0], a) - _value(curves[1], a), _value(curves[0], b, before=True) - _value(curves[1], b, before=True)
                if x * y < 0:
                    times.add(a + (b - a) * x / (x - y))
            times = sorted(times)
            points = [q for t in times for q in ((t, max(_value(c, t, before=True) for c in curves)), (t, max(_value(c, t) for c in curves)))]
        lamps[key] = {"level": [[bar(t), round(v, 4)] for t, v in _simple(points)],
                      "color": [[bar(a), bar(b), x, y] for a, b, x, y in _color(show, numbers[0])]}
    return {"name": name, "bars": bar(length), "bpm": round(grid.bpm, 3), "lamps": calm(lamps, grid.seconds_per_bar)}


# ---------------------------------------------------------------- as blocks of a show
LANE = {"name": "Z SoundSwitcha", "group": "agent"}


def blocks(show: dict, grid, sections: list[dict], fragment_id: str) -> tuple[list[Item], dict]:
    """(blocks, what was changed or left out): the light as one fragment block a part, the heads' positions and the
    strobe as ordinary blocks of the lanes they belong to."""
    end = sections[-1]["end_bar"]
    items = [Item("reczne", "fragment", s["start_bar"], s["end_bar"],
                  {"fragment": fragment_id, "from_bar": s["start_bar"], "lane": LANE["name"], "label": "Z SoundSwitcha"}) for s in sections]
    bar = lambda ms: round(max(1.0, min(end, grid.bar_at(ms / 1000))), 4)
    cues = sorted((bar(t), CUES.get(n, NOWHERE)) for t, n in show["all"]["cues"]) or [(1.0, NOWHERE)]
    moving = [(bar(a), bar(b)) for a, b, _ in show["all"]["moves"]]
    edges = sorted({1.0, end, *(c[0] for c in cues), *(e for m in moving for e in m)})
    heads: list[Item] = []
    for a, b in zip(edges, edges[1:]):
        if b - a < 1 / 16:
            continue
        name, position = [c for c in cues if c[0] <= a][-1][1] if cues[0][0] <= a else NOWHERE
        motion = "circle" if any(x <= a and b <= y for x, y in moving) else "stop"
        label = name + (" + ruch" if motion == "circle" else "")
        if heads and heads[-1].params["label"] == label:
            heads[-1].end_bar = b
            continue
        heads.append(Item("reczne", "move", a, b, {"position": position, "motion": motion, "cycle": 2, "size": "medium", "phase": "together",
                                                   "step": False, "lane": "Rec 1", "label": label, "only": ["target"]}))
    limit, gap, free, kept = (STROBE_MAX_SECONDS - 0.01) / grid.seconds_per_bar, STROBE_MIN_GAP_BARS, 1.0, []
    for a, b, *_ in sorted(show["all"]["strobe"]):
        a, b = bar(a), bar(b)
        start = max(a, free, b - limit)                    # the end of a stretch: where it builds to
        if b - start >= 0.25:
            kept.append(Item("reczne", "strobe", round(start, 4), b, {"fixtures": [*PARS, *COBS], "hz": 10.0, "color": "#ffffff",
                                                                      "level": 1.0, "lane": "Rec 3", "label": "strobo"}))
            free = b + gap
    seconds = lambda pairs: round(sum(b - a for a, b in pairs), 1)
    return items + heads + kept, {"strobe_was_s": seconds([(q[0] / 1000, q[1] / 1000) for q in show["all"]["strobe"]]),
                                  "strobe_now_s": round(sum(i.end_bar - i.start_bar for i in kept) * grid.seconds_per_bar, 1),
                                  "positions": len(cues), "moves": len(moving)}


def song_id(path: str) -> str:
    """The number SoundSwitch wrote into the music file's tags."""
    with open(path, "rb") as f:
        head = f.read(10)
        size = (head[6] << 21) | (head[7] << 14) | (head[8] << 7) | head[9] if head[:3] == b"ID3" else 0
        data = head + f.read(min(max(size, 1 << 16), 16 << 20))
    found = re.search(rb"SOUNDSWITCH_ID\x00+\{?([0-9A-Fa-f-]{36})", data)
    if not found:                                          # the same tag written as UTF-16
        wide = re.search("SOUNDSWITCH_ID".encode("utf-16-le") + rb".{0,12}?((?:[0-9A-Fa-f-]\x00){36})", data, re.S)
        if wide:
            return wide.group(1).decode("utf-16-le").upper()
        raise ValueError("ten plik nie ma pokazu w SoundSwitchu (brak znacznika SOUNDSWITCH_ID)")
    return found.group(1).decode().upper()


def import_show(lib, path: str, project: Path | str = PROJECT, sections: list | None = None) -> dict:
    """A proposal for the track with its SoundSwitch show. The project is only read; the user's show stays.
    `sections` ([[kind, from, to], ...]): the parts to cut it into, when the program's own are poor."""
    from .vdj_db import find
    if not project or not LAMPS:
        raise ValueError("w ustawieniach nie ma projektu SoundSwitcha (część „soundswitch”)")
    grid = find(lib.tracks, path).grid
    data = (Path(project) / f"{{{song_id(path)}}}.ssfile").read_bytes()
    source, name = parse(data), Path(path.replace("\\", "/")).stem
    piece = json.dumps(to_fragment(source, name, grid), ensure_ascii=False)
    show = copy.deepcopy(lib.current_show(path))
    if any(i.layer == "reczne" and not by_agent(i) and i.effect != "fragment" for i in show.items):
        raise ValueError("w tym utworze są już własne klocki: importuj do utworu bez nagrań")
    if sections is not None:
        parts = [Section(str(k), int(a), int(b)) for k, a, b in sections]
        check_sections(parts)
        show.items = [i for i in show.items if i.layer == "auto"]
        show = remake(show, parts, lib.rig, lib.bank)
    fragments.FOLDER.mkdir(parents=True, exist_ok=True)
    file_id = track_slug(path)
    target = fragments.FOLDER / f"{file_id}.json"
    if target.is_file() and target.read_text(encoding="utf-8") != piece:      # shows play that one: another import is another file
        file_id += "-" + hashlib.sha1(piece.encode("utf-8")).hexdigest()[:8]
        target = fragments.FOLDER / f"{file_id}.json"
    if not target.is_file():
        temp = target.with_suffix(".tmp")
        temp.write_text(piece, encoding="utf-8")
        temp.replace(target)
    items, notes = blocks(source, grid, show.track["sections"], file_id)
    # The fragment covers all the automation shows; its strobes would only stand in the way of these.
    show.items = [i for i in show.items if i.layer != "auto" or i.effect != "strobe"] + items
    lanes = show.track.setdefault("lanes", copy.deepcopy(DEFAULT_LANES))
    if all(l["name"] != LANE["name"] for l in lanes):
        lanes.insert(0, dict(LANE))
    return lib.save_proposal(path, show, "Twój pokaz z SoundSwitcha: kolory i jasność punkt po punkcie, pozycje głów po nazwach") | notes


def main() -> None:
    import argparse
    import sys
    from .agent import Agent, open_library
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Pokaz z SoundSwitcha jako propozycja (projekt SoundSwitcha jest tylko czytany)")
    parser.add_argument("track", help="id albo ścieżka utworu")
    parser.add_argument("--project", default=PROJECT)
    parser.add_argument("--sections", help='części utworu, np. [["intro",1,41],["drop",41,73]]')
    args = parser.parse_args()
    agent = Agent(open_library())
    try:
        print(json.dumps(import_show(agent.lib, agent.path(args.track), args.project, args.sections and json.loads(args.sections)), ensure_ascii=False))
    except (ValueError, OSError) as error:
        print(json.dumps({"ok": False, "errors": [str(error)]}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
