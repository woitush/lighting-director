"""The live mixer of the Występ page, like SoundSwitch's performance faders: live only, never in a show.

Faders (0..1): auto (what the automation lights), manual (what your recordings light), heads, pars, cob.
Knobs: move_rate (0.25..2: how fast heads move), move_size (0..1.5: how wide), strobe_rate (0.25..2),
fog (0.2..1: how much smoke the button gives);
lasers: 0 keeps every laser dark for the evening. The
safety rules come after the mixer (operator, guard) and the strobe never passes STROBE_MAX_HZ here either.
"""

from __future__ import annotations

import math

from .effects import COBS, HEADS, PARS, FixtureState
from .show import STROBE_MAX_HZ

DEFAULT = {"auto": 1.0, "manual": 1.0, "heads": 1.0, "pars": 1.0, "cob": 1.0,
           "move_rate": 1.0, "move_size": 1.0, "strobe_rate": 1.0, "fog": 1.0, "lasers": 1.0}
RANGES = {"auto": (0.0, 1.0), "manual": (0.0, 1.0), "heads": (0.0, 1.0), "pars": (0.0, 1.0), "cob": (0.0, 1.0),
          "move_rate": (0.25, 2.0), "move_size": (0.0, 1.5), "strobe_rate": (0.25, 2.0), "fog": (0.2, 1.0), "lasers": (0.0, 1.0)}
GROUPS = {"heads": HEADS, "pars": PARS, "cob": COBS}


def check(changes: dict) -> dict:
    """The changes, checked: known names, numbers within their range. ValueError otherwise."""
    out = {}
    for name, value in changes.items():
        if name not in RANGES:
            raise ValueError(f"nie ma takiego suwaka: {name}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name}: to nie jest liczba")
        low, high = RANGES[name]
        if not low <= value <= high:
            raise ValueError(f"{name}: od {low:g} do {high:g}")
        out[name] = round(float(value), 3)
    return out


def apply_groups(frame: dict[str, FixtureState], mix: dict) -> dict[str, FixtureState]:
    """Group faders over a frame (in place, also returned). The strobe rate works where the flashes are timed
    (strobe_hz below)."""
    for group, keys in GROUPS.items():
        level = mix.get(group, 1.0)
        if level != 1.0:
            for key in keys:
                if key in frame:
                    frame[key].intensity *= level
                    frame[key].uv *= level
    return frame


def strobe_hz(hz: float, rate: float = 1.0) -> float:
    """A strobe's speed with the mixer's strobe rate, never past the limit."""
    return min(STROBE_MAX_HZ, hz * rate) if rate != 1.0 else hz


CATCH_UP = 0.25        # back at 100 %: the movement runs up to a quarter faster or slower until in step again


class MotionClock:
    """How far the heads' movement is ahead of the music (in the music's own units: seconds or bars) with the
    mixer's movement rate. Paused: nothing changes, the heads stand. A loop or a jump keeps the offset, so the
    heads jump exactly as they would at 100 % (smooth when the loop is whole cycles). Back at 100 % the offset
    melts away gently; another track starts in step."""

    def __init__(self, step_max: float):
        self.step_max, self.last, self.offset, self.key = step_max, None, 0.0, None

    def offset_at(self, x: float, rate: float, key=None) -> float:
        if key != self.key:
            self.key, self.offset, self.last = key, 0.0, None
        if self.last is not None:
            dx = x - self.last
            if 0 < dx <= self.step_max:
                self.offset += dx * (rate - 1.0)
                if rate == 1.0 and self.offset:
                    self.offset -= math.copysign(min(abs(self.offset), dx * CATCH_UP), self.offset)
        self.last = x
        return self.offset
