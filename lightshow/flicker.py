"""Hidden strobing: the whole room flashing fast through brightness alone, which the strobe rules cannot see.

The same rule as for a strobe: at most STROBE_MAX_SECONDS at a time, then STROBE_MIN_GAP_BARS without it. Beyond that
the flashes are thinned out (the light stays on across some of the gaps) to CALM_PER_S or fewer. Chases, where the
lamps take turns, do not count: the room as a whole does not flash.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
import math

from .show import STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS

FAST_PER_S = 5               # this many whole-room flashes in a second is a strobe
CALM_PER_S = 3.6             # what is left of it (a block may play up to a quarter faster on another track)
SWING = 0.25                 # a flash: the room's average falls and rises by this much
STEP_S = 0.01


def _room(lamps: dict, seconds_per_bar: float):
    import numpy as np
    first = min(l["level"][0][0] for l in lamps.values() if l["level"])
    last = max(l["level"][-1][0] for l in lamps.values() if l["level"])
    bars = np.arange(first, last, STEP_S / seconds_per_bar)
    total = np.zeros(len(bars))
    for lamp in lamps.values():
        x = np.array([p[0] for p in lamp["level"]], dtype=float)
        total += np.interp(bars, x + np.arange(len(x)) * 1e-9, [p[1] for p in lamp["level"]])
    return bars, total / max(1, len(lamps))


def flashes(bars, room) -> list[tuple[float, float]]:
    """(peak before the gap, peak after it) in bars, for every dark gap of the whole room."""
    out, up, high, low, peak = [], True, -1.0, 0.0, None
    before = None
    for bar, value in zip(bars.tolist(), room.tolist()):
        if up:
            if value > high:
                high, peak = value, bar
                if before is not None:
                    out[-1] = (before, bar)
            elif value < high - SWING:
                up, low, before = False, value, peak
        elif value < low:
            low = value
        elif value > low + SWING:
            up, high, peak = True, value, bar
            out.append((before, bar))
    return out


def runs(gaps: list, seconds_per_bar: float) -> list[tuple[int, int]]:
    """Stretches of gaps (first, one past the last) that together flash at least FAST_PER_S."""
    at = [g[1] * seconds_per_bar for g in gaps]
    fast = [bisect_left(at, t + 0.98) - bisect_left(at, t) >= FAST_PER_S for t in at]
    out, k = [], 0
    while k < len(at):
        if not fast[k]:
            k += 1
            continue
        j, end = k, at[k] + 1.0
        while j + 1 < len(at) and at[j + 1] <= end:
            j += 1
            if fast[j]:
                end = at[j] + 1.0
        out.append((k, j + 1))
        k = j + 1
    return out


def too_long(lamps: dict, seconds_per_bar: float) -> float:
    """Seconds of whole-room flashing beyond what a strobe may last."""
    gaps = flashes(*_room(lamps, seconds_per_bar))
    lengths = [(gaps[b - 1][1] - gaps[a][0]) * seconds_per_bar for a, b in runs(gaps, seconds_per_bar)]
    return round(sum(max(0.0, x - STROBE_MAX_SECONDS) for x in lengths), 2)


def calm(lamps: dict, seconds_per_bar: float) -> dict:
    """The same light with the hidden strobing cut down to the strobe rules."""
    lamps = {k: v | {"level": [list(p) for p in v["level"]]} for k, v in lamps.items()}
    for _ in range(4):                                   # what is left may still add up with its neighbours
        gaps, free, bridged = flashes(*_room(lamps, seconds_per_bar)), -math.inf, []
        for a, b in runs(gaps, seconds_per_bar):
            begin = gaps[a][0]
            allowed = begin + (STROBE_MAX_SECONDS - 0.2) / seconds_per_bar if begin >= free else begin
            rest = [g for g in gaps[a:b] if g[1] > allowed]
            free = max(allowed, begin) + STROBE_MIN_GAP_BARS
            if (gaps[b - 1][1] - begin) * seconds_per_bar <= STROBE_MAX_SECONDS and allowed > begin or len(rest) < 2:
                continue
            rate = len(rest) / max(1e-6, (rest[-1][1] - rest[0][0]) * seconds_per_bar)
            keep = max(2, math.ceil(rate / CALM_PER_S))
            bridged += [g for n, g in enumerate(rest) if n % keep]
        if not bridged:
            break
        for lamp in lamps.values():
            lamp["level"] = _bridge(lamp["level"], bridged)
    return lamps


def _bridge(level: list, gaps: list) -> list:
    """Straight across each gap, from the peak before it to the peak after it."""
    def at(bar):
        times = [p[0] for p in level]
        k = bisect_right(times, bar)
        if k == 0 or k == len(level):
            return level[0][1] if k == 0 else level[-1][1]
        (a, x), (b, y) = level[k - 1], level[k]
        return x + (y - x) * (bar - a) / (b - a) if b > a else y
    out, k = [], 0
    ends = [(a, b, at(a), at(b)) for a, b in gaps]
    for a, b, x, y in ends:
        while k < len(level) and level[k][0] < a:
            out.append(level[k]); k += 1
        out += [[a, round(max(x, 0), 4)], [b, round(y, 4)]]
        while k < len(level) and level[k][0] <= b:
            k += 1
    return out + level[k:]
