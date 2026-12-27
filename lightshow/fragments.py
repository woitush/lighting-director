"""Fragments: light recorded elsewhere (a SoundSwitch show), played point by point by a block.

A fragment is a file `<id>.json` in shows/fragmenty: {"name", "bars", "lamps": {key: {"level": [[bar, 0..1], ...],
"color": [[from, to, "#rrggbb", "#rrggbb"], ...]}}}, bars counted from 1. Two points on the same bar are a jump.
The block (effect "fragment", params {"fragment": id, "from_bar": x}) plays it from bar x, wherever the block stands,
so it can be moved, copied, cut and covered like any other.
"""

from __future__ import annotations

from bisect import bisect_right
import json
import os
from pathlib import Path
import re

from .effects import Ctx, _set, color
from .settings import DATA

FOLDER = Path(os.environ.get("LIGHTSHOW_FRAGMENTS", DATA / "shows" / "fragmenty"))
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")
_cache: dict[str, tuple] = {}


def load(name: str, seconds_per_bar: float | None = None) -> dict | None:
    """The fragment, or None when there is no such (good) file. Read again when the file changes. Played faster than
    it was made (`seconds_per_bar` of the track) its fast flashing is thinned out again, to keep to the strobe rules."""
    if not isinstance(name, str) or not _ID.match(name):
        return None
    file = Path(FOLDER) / f"{name}.json"
    try:
        stamp = file.stat().st_mtime_ns
        if _cache.get(name, (None,))[0] != (str(file), stamp):
            data = json.loads(file.read_text(encoding="utf-8"))
            _cache[name] = ((str(file), stamp), _index(data), {})
        _, data, faster = _cache[name]
        if seconds_per_bar and data.get("bpm") and seconds_per_bar < 0.98 * 240 / data["bpm"]:
            tempo = round(seconds_per_bar, 2)
            if tempo not in faster:
                from .flicker import calm
                faster[tempo] = _index(data | {"lamps": calm(data["lamps"], tempo)})
            return faster[tempo]
        return data
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _index(data: dict) -> dict:
    for lamp in data["lamps"].values():
        lamp["at"] = [p[0] for p in lamp["level"]]
        lamp["from"] = [c[0] for c in lamp["color"]]
    return data


def level_at(lamp: dict, bar: float) -> float:
    points, k = lamp["level"], bisect_right(lamp["at"], bar)
    if k == 0:
        return 0.0
    if k == len(points):
        return points[-1][1]
    (a, x), (b, y) = points[k - 1], points[k]
    return x + (y - x) * (bar - a) / (b - a) if b > a else y


def color_at(lamp: dict, bar: float) -> tuple[float, float, float]:
    k = bisect_right(lamp["from"], bar)
    if k == 0:
        return (1.0, 1.0, 1.0)
    a, b, x, y = lamp["color"][k - 1]
    f = min(1.0, (bar - a) / (b - a)) if b > a else 1.0
    return tuple(p + (q - p) * f for p, q in zip(color(x), color(y)))


def fragment(ctx: Ctx) -> None:
    data = load(ctx.params.get("fragment"), ctx.seconds_per_bar)
    if data is None:
        return
    bar = float(ctx.params.get("from_bar", 1.0)) + ctx.bar - ctx.item.start_bar
    for key, lamp in data["lamps"].items():
        if key in ctx.frame:
            _set(ctx, key, level_at(lamp, bar), color_at(lamp, bar))


def begin_later(params: dict, bars: float) -> dict:
    """The params of a block whose beginning was cut off by `bars`: the rest plays on as it did."""
    if params.get("look") == "hit":                        # a flash of the home lamps goes on fading
        return params | {"skip": params.get("skip", 0.0) + bars}
    return params | {"from_bar": params.get("from_bar", 1.0) + bars} if "fragment" in params else params
