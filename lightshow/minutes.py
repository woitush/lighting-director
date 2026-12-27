"""Minutes and bars. The owner says „1:32”, the program works in bars: a time "m:ss" may stand wherever a bar does."""

from __future__ import annotations

import math
import re

from .grid import Grid

TIME = re.compile(r"(\d{1,3}):([0-5]\d)(\.\d+)?")


def clock(seconds: float) -> str:
    """As the player and the editor show it: whole seconds, never rounded up."""
    whole = int(seconds + 1e-6)
    return f"{whole // 60}:{whole % 60:02d}"


def is_time(value) -> bool:
    return isinstance(value, str) and ":" in value


def in_bars(grid: Grid, value, step: float):
    """The bar of a time "m:ss" or "m:ss.f" (counted from the start of the file), on the nearest `step` of a bar.
    Anything that is not a time comes back as it was. "1:32" is any moment while the clock shows 1:32, so a bar that
    begins within that second wins."""
    if not is_time(value):
        return value
    found = TIME.fullmatch(value.strip())
    if not found:
        raise ValueError(f"„{value}” is not a time: write m:ss, for example 1:32 or 1:32.5")
    begin = 60 * int(found[1]) + int(found[2]) + float(found[3] or 0)
    if found[3] is None:
        bar = math.ceil(grid.bar_at(begin) - 1e-6)
        if bar >= 1 and grid.seconds_at(bar) < begin + 1 - 1e-6:
            return bar
        begin += 0.5
    exact = grid.bar_at(begin)
    if exact < 0.5:
        raise ValueError(f"{value} is before the first counted bar ({clock(grid.first_beat)}): nothing can be placed there")
    bar = max(1.0, math.floor(exact / step + 0.5) * step)
    return int(bar) if bar == int(bar) else bar


class Placer:
    """Turns the times of one proposal into bars and remembers where each of them landed."""

    def __init__(self, grid: Grid, last: float):
        self.grid, self.last, self._found = grid, last, {}

    def bar(self, value, step: float):
        bar = in_bars(self.grid, value, step)
        if is_time(value):
            if self.last and bar > self.last + 1:
                raise ValueError(f"{value} is after the end of the track ({clock(self.grid.seconds_at(self.last))})")
            bar = min(bar, self.last) if self.last else bar
            self.note(value, bar)
        return bar

    def note(self, value: str, bar) -> None:
        self._found[value] = bar

    def bars(self, raws, step: float):
        """Copies of the entries with bars for times; a short thing given in times lasts at least a beat."""
        if not isinstance(raws, list):
            return raws
        out = []
        for raw in raws:
            if isinstance(raw, dict):
                timed = is_time(raw.get("start_bar")) and is_time(raw.get("end_bar"))
                raw = raw | {k: self.bar(raw[k], step) for k in ("start_bar", "end_bar") if k in raw}
                if timed and raw["end_bar"] == raw["start_bar"]:
                    raw["end_bar"] = raw["start_bar"] + step
            out.append(raw)
        return out

    @property
    def placed(self) -> list[dict]:
        return [{"time": time, "bar": bar} for time, bar in self._found.items()]
