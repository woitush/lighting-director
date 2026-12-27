"""Moving-head positions and motions: where each beam points, as a function of the beat.

A position gives each head a base direction; a motion swings the beam around it
(sideways = horizontal, up-down = across it), one full cycle per `cycle` bars.
Directions, not pan/tilt, so the same moves work for a beam straight up or down
and stay right once the heads are calibrated (engine.to_dmx turns them into pan/tilt).
"""

from __future__ import annotations

import math

from .rig import CONSOLE_Z
from .settings import HEADS

POSITIONS = ("center", "dj", "crossed", "up", "down", "fan", "decenter", "left", "right")
MOTIONS = ("stop", "circle", "eight", "pan", "tilt", "wave")
WAVE_DIP = 0.55            # FALA: each head's dip lasts this share of the cycle
WAVE_STAGGER = 0.12        # ...and starts this much after the previous head (with four, 4 starts before 1 is back)
CYCLES = (4, 2, 1, 0.5, 0.25)
PHASES = ("together", "mirror", "alternate", "wave")
SIZES = {"small": 10, "medium": 20, "large": 35}
UP_LEAN_DEG = 30.0           # UP leans this much from vertical towards the room centre
DECENTER_REACH_M, DECENTER_Z = 1.0, 1.2


def _norm(v):
    length = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / length for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _towards(pos, point):
    return _norm(tuple(p - q for p, q in zip(point, pos)))


def base_direction(rig, position: str, head: str) -> tuple[float, float, float]:
    pos = rig.fixtures[head].pos
    room, zone = rig.layout["room"], rig.layout["crowd_zone"]
    width, depth = room["width_m"], room["depth_m"]
    cx, cy = rig.crowd_center()
    if position == "center":
        return _towards(pos, (cx, cy, 0.0))
    if position == "dj":
        return _towards(pos, (*rig.console(), CONSOLE_Z))
    if position == "crossed":
        span = zone["x2"] - zone["x1"]
        x = zone["x1"] + (0.75 if pos[0] < width / 2 else 0.25) * span
        y = min(max(pos[1], zone["y1"]), zone["y2"])
        return _towards(pos, (x, y, 0.0))
    if position in ("left", "right"):          # Stage Left / Stage Right in SoundSwitch
        fraction = 0.25 if position == "left" else 0.75
        return _towards(pos, (zone["x1"] + fraction * (zone["x2"] - zone["x1"]), cy, 0.0))
    if position == "up":
        hx, hy = _norm((width / 2 - pos[0], depth / 2 - pos[1], 0.0))[:2]
        lean = math.radians(UP_LEAN_DEG)
        return _norm((hx * math.sin(lean), hy * math.sin(lean), math.cos(lean)))
    if position == "down":
        return (0.0, 0.0, -1.0)
    if position == "fan":
        order = sorted(HEADS, key=lambda h: (rig.fixtures[h].pos[0], rig.fixtures[h].pos[1]))
        x = width * (0.15 + 0.7 * (order.index(head) / (len(order) - 1) if len(order) > 1 else 0.5))
        return _towards(pos, (x, depth / 2, 0.0))
    if position == "decenter":
        ox, oy = _norm((pos[0] - cx, pos[1] - cy, 0.0))[:2]
        x = min(max(pos[0] + ox * DECENTER_REACH_M, 0.05), width - 0.05)
        y = min(max(pos[1] + oy * DECENTER_REACH_M, 0.05), depth - 0.05)
        return _towards(pos, (x, y, DECENTER_Z))
    raise ValueError(f"nieznana pozycja „{position}”")


def _offset(motion: str, phi: float) -> tuple[float, float]:
    if motion == "stop":
        return 0.0, 0.0
    if motion == "circle":
        return math.cos(phi), math.sin(phi)
    if motion == "eight":
        return math.sin(phi), math.sin(2 * phi) / 2
    if motion == "pan":
        return math.sin(phi), 0.0
    if motion == "tilt":
        return 0.0, math.sin(phi)
    raise ValueError(f"nieznany ruch „{motion}”")


def check(spec: dict) -> dict:
    """The spec with its values checked (ValueError on anything unknown)."""
    if spec.get("position") not in POSITIONS:
        raise ValueError(f"nieznana pozycja „{spec.get('position')}”")
    if spec.get("motion") not in MOTIONS:
        raise ValueError(f"nieznany ruch „{spec.get('motion')}”")
    if spec.get("cycle") not in CYCLES:
        raise ValueError(f"nieznane tempo „{spec.get('cycle')}”")
    if spec.get("phase") not in PHASES:
        raise ValueError(f"nieznana faza „{spec.get('phase')}”")
    if spec.get("size") not in SIZES:
        raise ValueError(f"nieznana wielkość „{spec.get('size')}”")
    return {key: spec[key] for key in ("position", "motion", "cycle", "phase", "size")} | {"step": bool(spec.get("step"))}


def move_direction(rig, head: str, spec: dict, beats: float) -> tuple[float, float, float]:
    d = base_direction(rig, spec["position"], head)
    horizontal = (-d[1], d[0], 0.0)
    u = _norm(horizontal) if math.hypot(*horizontal[:2]) > 1e-6 else (1.0, 0.0, 0.0)
    v = _cross(d, u)
    index = HEADS.index(head)
    if spec["phase"] == "mirror" and rig.fixtures[head].pos[0] > rig.layout["room"]["width_m"] / 2:
        u = tuple(-c for c in u)
    cycles = beats / (4 * spec["cycle"])
    if spec.get("step"):
        cycles = (math.floor(cycles * 4) + 0.5) / 4
    phi = 2 * math.pi * cycles
    if spec["phase"] == "alternate" and index % 2:
        phi += math.pi
    elif spec["phase"] == "wave":
        phi += index * math.pi / 2
    if spec["motion"] == "wave":
        # Mexican wave: heads wait up high; a dip to the bottom and back runs 1, 2, 3, 4,
        # overlapping (head 4 starts while head 1 is still coming back), then a short rest.
        if v[2] < 0:
            v = tuple(-c for c in v)                         # +v = higher in the room
        x_in = (cycles - index * WAVE_STAGGER) % 1.0
        dip = math.sin(math.pi * x_in / WAVE_DIP) ** 2 if x_in < WAVE_DIP else 0.0
        x, y = 0.0, 1.0 - 2.0 * dip
    else:
        x, y = _offset(spec["motion"], phi)
    a = math.tan(math.radians(SIZES[spec["size"]])) * float(spec.get("amp", 1.0))
    return _norm(tuple(dc + a * (x * uc + y * vc) for dc, uc, vc in zip(d, u, v)))


def move(ctx) -> None:
    """Effect: heads follow a position + motion. Params: the spec + level, color."""
    from .effects import _set, color
    p = ctx.params if ctx.motion_size == 1.0 else ctx.params | {"amp": ctx.motion_size}
    beats = ((ctx.bar if ctx.motion_bar is None else ctx.motion_bar) - 1.0) * 4
    for head in HEADS:
        pos = ctx.rig.fixtures[head].pos
        d = move_direction(ctx.rig, head, p, beats)
        target = tuple(pc + 6.0 * dc for pc, dc in zip(pos, d))
        _set(ctx, head, p.get("level", 0.9), color(p.get("color")), target)
