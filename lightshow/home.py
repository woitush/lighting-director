"""Hue and Govee lamps and the LED strips as the room's background.

They take their colour and brightness from the DMX lamps nearest to what they light: a break dims them, a drop
brightens them, a strobe leaves them as they were; where the show gives them a part of their own (home_show.py, `own`)
they play that instead. Slow ones (the strips) are smoothed; "quick" ones (Hue, Hexa,
Glide) follow the beat, but fall back slowly enough that a fast series of flashes reaches them as a steady light.
This only works the colours out, for the simulator and for whoever sends them on (home_out.py, ha.py).

`home.lights` in the settings file: [{"key", "name", "kind": "spot"|"hexa"|"glide"|"strip"|"back", "pos": [x, y, z],
"wall"?: "A".."D", "aim"?: [dx, dy, dz] (spot), "path"?: [[x, y], ...] (strip), "in_room"?: false,
"lights"?: [x, y] (the place it shines on, when that is not where it hangs), "quick"?: true, "govee"?: model,
"as_one"?: name (lamps with the same name always look the same), "entity"?: its name in Home Assistant (ha.py)}]
A Hue spot's name is its name on the bridge.
"""

from __future__ import annotations

import math

from .effects import HEADS, PARS

KINDS = ("spot", "hexa", "glide", "strip", "back")
FULL = 0.7                   # the background never outshines the show
UP_S, DOWN_S = 0.25, 0.8     # how fast they follow: up on a drop, down after it
QUICK_UP_S, QUICK_DOWN_S = 0.04, 0.3   # a beat is 0.3-0.6 s; faster flashes than that melt together
OWN_UP_S, OWN_DOWN_S = 0.02, 0.08       # a part of their own is drawn with its own fall: only its corners are rounded
NEAR_M = 1.0                 # softens the pull of a fixture right beside a lamp


class HomeLights:
    def __init__(self, lamps: list[dict], rig):
        self.lamps, self.rig = lamps, rig
        self.weights = {}
        for lamp in lamps:
            near = {k: 1 / (NEAR_M + math.dist(lamp.get("lights", lamp["pos"][:2]), rig.fixtures[k].pos[:2]) ** 2) ** 2
                    for k in (*PARS, *HEADS) if k in rig.fixtures}
            total = sum(near.values())
            self.weights[lamp["key"]] = {k: w / total for k, w in near.items()}
        self.speed = {l["key"]: (QUICK_UP_S, QUICK_DOWN_S) if l.get("quick") else (UP_S, DOWN_S) for l in lamps}
        self.now = {lamp["key"]: (0.0, 0.0, 0.0) for lamp in lamps}
        ones: dict[str, list] = {}                    # lamps that are to look like one: the two halves of the ceiling
        for lamp in lamps:
            if lamp.get("as_one"):
                ones.setdefault(lamp["as_one"], []).append(lamp["key"])
        self.ones = list(ones.values())
        self.at: float | None = None

    @classmethod
    def make(cls, lamps: list[dict], rig) -> "HomeLights":
        """The lamps in the room; none or a bad one: none (never a reason to stop the lights)."""
        try:
            for lamp in lamps:
                if lamp["kind"] not in KINDS or not isinstance(lamp["key"], str) or len(lamp["pos"]) != 3 \
                        or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in lamp["pos"]):
                    raise ValueError(f"zła lampa: {lamp}")
            return cls([l for l in lamps if l.get("in_room", True)], rig)
        except (ValueError, KeyError, TypeError) as error:
            print(f"Lampy domowe pominięte: {error!r}", flush=True)
        return cls([], rig)

    def target(self, frame: dict, own: dict | None = None) -> dict[str, tuple | None]:
        """What each lamp should show with this frame; None: only a strobe plays there, stay as you are."""
        out = {}
        for key, near in self.weights.items():
            if own and key in own:
                out[key] = own[key]
                continue
            calm = {k: w for k, w in near.items() if not frame[k].strobe_hz}
            total = sum(calm.values())
            out[key] = None if total <= 0 else tuple(
                FULL * sum(w * frame[k].intensity * frame[k].color[c] for k, w in calm.items()) / total for c in range(3))
        for keys in self.ones:
            seen = [out[k] for k in keys if out[k] is not None]
            same = own[keys[0]] if own and keys[0] in own else tuple(sum(v) / len(seen) for v in zip(*seen)) if seen else None
            out |= dict.fromkeys(keys, same)
        return out

    def step(self, frame: dict, now: float, hold: bool = False, own: dict | None = None) -> dict[str, tuple]:
        passed = 0.0 if self.at is None else max(0.0, min(1.0, now - self.at))
        self.at = now
        if hold:
            return dict(self.now)
        for key, goal in self.target(frame, own).items():
            if goal is not None:
                was = self.now[key]
                up, down = self.speed[key]
                if own and key in own and up == QUICK_UP_S:
                    up, down = OWN_UP_S, OWN_DOWN_S
                share = 1 - math.exp(-passed / (up if sum(goal) > sum(was) else down))
                self.now[key] = tuple(a + (b - a) * share for a, b in zip(was, goal))
        return dict(self.now)

    @staticmethod
    def bytes(colours: dict) -> dict[str, list[int]]:
        return {key: [max(0, min(255, round(255 * v))) for v in rgb or (0, 0, 0)] for key, rgb in colours.items()}
