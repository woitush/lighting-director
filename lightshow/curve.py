"""The strength curve of a block: how strong it is from its beginning to its end.

params["curve"] is a list of points [x, level]: x from 0 (the block's start) to 1 (its end), level 0..1, straight between
them. Two points at the same x are a step. A block without one is as strong all the way as it always was. The curve
stretches with the block; a cut keeps the part that is left.
"""

from __future__ import annotations

import math

EFFECTS = ("strobe", "hit", "uv", "fade", "home", "palette", "move")      # a laser is on or off, smoke is a burst
MAX_POINTS = 32


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def problem(points) -> str | None:
    """Why this is no curve; None: it is one."""
    if not isinstance(points, list) or not 2 <= len(points) <= MAX_POINTS:
        return f"krzywa: od 2 do {MAX_POINTS} punktów"
    last = 0.0
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or not all(_number(v) and 0 <= v <= 1 for v in point):
            return "krzywa: miejsce i siła od 0 do 100%"
        if point[0] < last:
            return "krzywa: punkty po kolei, od początku do końca"
        last = point[0]
    return None


def at(points, x: float) -> float:
    """The level at x (0..1); before the first point and after the last one it stays as there."""
    before = points[0]
    for point in points:
        if point[0] > x:
            if point[0] == before[0]:
                return point[1]
            f = max(0.0, (x - before[0]) / (point[0] - before[0]))
            return before[1] + (point[1] - before[1]) * f
        before = point
    return before[1]


def level(item, bar: float) -> float | None:
    """How strong this block is at this bar; None: it has no curve."""
    points = item.params.get("curve")
    if not points or item.effect not in EFFECTS:
        return None
    return at(points, min(1.0, max(0.0, (bar - item.start_bar) / max(1e-9, item.end_bar - item.start_bar))))


def part(points, a: float, b: float) -> list[list[float]]:
    """The curve of the part between a and b (0..1) of a block."""
    if a <= 0 and b >= 1:
        return [list(p) for p in points]
    inside = [[(x - a) / (b - a), y] for x, y in points if a < x < b]
    return [[round(x, 6), round(y, 6)] for x, y in [[0.0, at(points, a)], *inside, [1.0, at(points, b - 1e-9)]]]
