"""Fixtures in the room: physical place, DMX address, channel map, calibration."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import math

from . import settings


@dataclass
class Fixture:
    key: str
    kind: str
    start: int
    pos: tuple[float, float, float]
    channels: dict[str, int]
    verified: bool = True
    width: int = 0                     # how many DMX channels it takes
    beam: str | None = None            # a laser's colours in the simulator: "green" or "rgb"
    rest: dict[int, int] = field(default_factory=dict)      # channel -> where it stands all the time (a shutter kept open)
    dimmer: tuple[int, int] | None = None                   # only this stretch of the dimmer's channel dims; the rest is a strobe

    def level(self, share: float) -> int:
        """The dimmer's value for this much light, 0..1."""
        lo, hi = self.dimmer or (0, 255)
        return 0 if share <= 0 else max(lo, min(hi, round(lo + (hi - lo) * min(1.0, share))))

    def __post_init__(self):
        self.width = self.width or max(self.channels.values(), default=1)

    @property
    def addresses(self) -> range:
        return range(self.start, self.start + self.width)


class Rig:
    def __init__(self, fixtures: dict[str, Fixture], layout: dict, cal: dict, allow: dict | None = None):
        self.fixtures = fixtures
        self.layout = layout
        self.cal = cal
        self.allow = {"strobe": False, "lasers": False, "fog": False} | (allow or {})

    @classmethod
    def load(cls, path=None) -> "Rig":
        """The room of the settings file (settings.py); path: another one."""
        return cls.of(settings.read(path) if path else settings.ROOM)

    @classmethod
    def of(cls, room: dict) -> "Rig":
        """From checked settings (settings.check)."""
        room = copy.deepcopy(room)
        fixtures = {lamp["key"]: Fixture(lamp["key"], lamp["kind"], lamp["start"], lamp["pos"], lamp["channels"], True, lamp["width"], lamp["beam"],
                                       lamp["rest"], lamp["dimmer"])
                    for lamp in room["lamps"]}
        smoke = next((f.channels["smoke"] for f in fixtures.values() if f.kind == "fog"), 1)
        cal = {"assign": {"verified": True}, "cob": {"verified": True},
               "head": room["head"] | {"verified": True, "mounts": {lamp["key"]: lamp["hang"] for lamp in room["lamps"] if lamp["kind"] == "head"}},
               "heads": {}, "fog": {"channel": smoke, "on": room["fog_on"], "verified": room["allow"]["fog"]},
               "lasers": {"approved": room["laser_looks"] if room["allow"]["lasers"] else []}}
        cal["heads"] = {lamp["key"]: cal["head"] | lamp["head"] for lamp in room["lamps"] if lamp["head"]}     # of another make than the rest
        return cls(fixtures, {k: room[k] for k in ("room", "crowd_zone", "dj_console", "furniture", "pipes")}, cal, room["allow"])

    @property
    def fog(self) -> str | None:
        """The smoke machine's key, if there is one."""
        return next((key for key, f in self.fixtures.items() if f.kind == "fog"), None)

    def address(self, key: str, attr: str) -> int:
        fixture = self.fixtures[key]
        return fixture.start + fixture.channels[attr] - 1

    def crowd_center(self) -> tuple[float, float]:
        zone = self.layout["crowd_zone"]
        return ((zone["x1"] + zone["x2"]) / 2, (zone["y1"] + zone["y2"]) / 2)

    def middle(self) -> tuple[float, float, float]:
        """The middle of the floor, one of the spots heads are aimed at by hand."""
        room = self.layout["room"]
        return (room["width_m"] / 2, room["depth_m"] / 2, 0.0)

    def console(self) -> tuple[float, float]:
        console = self.layout["dj_console"]
        return (console["x"], console["y"])


CONSOLE_Z = 1.0      # the top of the desk


def head_of(cal: dict, key: str) -> dict:
    """What is known about this head: its own numbers, else those all heads share."""
    return cal.get("heads", {}).get(key) or cal["head"]


def _to16(degrees: float, full_range: float) -> int:
    return max(0, min(65535, round(degrees / full_range * 65535)))


def _dot(a, b) -> float:
    return sum(x * y for x, y in zip(a, b))


def _unit(v) -> tuple[float, float, float]:
    length = math.sqrt(_dot(v, v)) or 1.0
    return tuple(x / length for x in v)


def _mount_axes(mount: dict):
    """The way a head looks at mid tilt, and two directions across it."""
    down, side = math.radians(mount["axis_down_deg"]), math.radians(mount["side_deg"])
    n = (math.cos(down) * math.cos(side), math.cos(down) * math.sin(side), -math.sin(down))
    u = (-math.sin(side), math.cos(side), 0.0)
    w = (n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0])
    return n, u, w


ANCHOR_REACH_DEG = 20.0


def _pull(v, mount: dict) -> tuple[float, float, float]:
    """How far hand-aimed points move a direction; fades with the angle from them."""
    total, out = 0.0, [0.0, 0.0, 0.0]
    for anchor in mount.get("anchors", ()):
        angle = math.degrees(math.acos(max(-1.0, min(1.0, _dot(v, anchor["want"])))))
        weight = math.exp(-(angle / ANCHOR_REACH_DEG) ** 2)
        total += weight
        for k in range(3):
            out[k] += weight * (anchor["got"][k] - anchor["want"][k])
    return tuple(x / max(1.0, total) for x in out)


def _way(head: dict) -> int:
    """1; -1 for heads whose pan grows the other way round ("pan_reversed" in the settings)."""
    return -1 if head.get("pan_reversed") else 1


def _mounted(head: dict, mount: dict, target_dir, near, lit: bool) -> tuple[int, int]:
    n, u, w = _mount_axes(mount)
    pull = _pull(target_dir, mount)
    v = _unit(tuple(a + b for a, b in zip(target_dir, pull)))
    away = math.degrees(math.acos(max(-1.0, min(1.0, _dot(v, n)))))
    around = math.degrees(math.atan2(_dot(v, w), _dot(v, u))) * _way(head)
    pan_range, tilt_range = head["pan_range_deg"], head["tilt_range_deg"]
    away = min(away, tilt_range / 2)          # beyond the end stop: as far that way as the head goes
    ways = []
    for sign, turn in ((1, 0.0), (-1, 180.0)):
        for full in range(-3, 4):
            pan = mount["pan_zero_deg"] - around - turn + 360.0 * full + pan_range / 2
            if 0.0 <= pan <= pan_range:
                ways.append((_to16(pan, pan_range), _to16(sign * away + tilt_range / 2, tilt_range)))

    def travel(way):
        middle = abs(way[0] - 32768)
        if near is None:
            return middle
        # A lit head takes the shortest way on; a dark one also winds back towards mid range.
        return max(abs(way[0] - near[0]), abs(way[1] - near[1])) + (0 if lit else middle)

    return min(ways, key=travel)


def head_pan_tilt(fx: Fixture, cal: dict, target: tuple[float, float, float],
                  near: tuple[int, int] | None = None, lit: bool = True) -> tuple[int, int]:
    """16-bit pan and tilt that point a head at a point in the room.

    With a mount in the calibration ("hang" in the settings) the head hangs as it really does; `near`
    is where it points now, so that of the two or three ways to one spot it takes the closest."""
    head = head_of(cal, fx.key)
    vx, vy, vz = (t - p for t, p in zip(target, fx.pos))
    mount = head.get("mounts", {}).get(fx.key)
    if mount:
        return _mounted(head, mount, _unit((vx, vy, vz)), near, lit)
    length = math.sqrt(vx * vx + vy * vy + vz * vz) or 1.0
    azimuth = math.degrees(math.atan2(vy, vx))
    pan = (azimuth - head["pan_offset_deg"]) % 360.0
    candidates = [pan + turn for turn in (0.0, 360.0) if pan + turn <= head["pan_range_deg"]]
    pan = min(candidates, key=lambda value: abs(value - head["pan_range_deg"] / 2))
    from_down = math.degrees(math.acos(max(-1.0, min(1.0, -vz / length))))
    tilt = from_down if head["tilt_zero_down"] else 180.0 - from_down
    return _to16(pan, head["pan_range_deg"]), _to16(tilt, head["tilt_range_deg"])


def head_direction(fx: Fixture, cal: dict, pan16: int, tilt16: int) -> tuple[float, float, float]:
    """Unit beam direction for given 16-bit pan and tilt (inverse of head_pan_tilt)."""
    head = head_of(cal, fx.key)
    mount = head.get("mounts", {}).get(fx.key)
    if mount:
        n, u, w = _mount_axes(mount)
        around = math.radians(mount["pan_zero_deg"] - (pan16 / 65535 - 0.5) * head["pan_range_deg"]) * _way(head)
        away = math.radians((tilt16 / 65535 - 0.5) * head["tilt_range_deg"])
        beam = tuple(math.cos(away) * a + math.sin(away) * (math.cos(around) * b + math.sin(around) * c)
                     for a, b, c in zip(n, u, w))
        seen = beam
        for _ in range(12):           # undo the pull of the hand-aimed points
            seen = _unit(tuple(b - p for b, p in zip(beam, _pull(seen, mount))))
        return seen
    azimuth = math.radians(pan16 / 65535 * head["pan_range_deg"] + head["pan_offset_deg"])
    tilt = tilt16 / 65535 * head["tilt_range_deg"]
    from_down = math.radians(tilt if head["tilt_zero_down"] else 180.0 - tilt)
    return (math.sin(from_down) * math.cos(azimuth),
            math.sin(from_down) * math.sin(azimuth),
            -math.cos(from_down))
