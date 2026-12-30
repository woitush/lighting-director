"""Named effects. Each writes fixture states for the current moment."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import cycle
import math
from typing import Callable

from .rig import CONSOLE_Z
from .settings import COBS, HEADS, PARS  # noqa: F401 — the rest of the program takes them from here

WHITE = (1.0, 1.0, 1.0)


@dataclass
class FixtureState:
    intensity: float = 0.0
    color: tuple[float, float, float] = WHITE
    target: tuple[float, float, float] | None = None
    strobe_hz: float = 0.0
    uv: float = 0.0
    own_strobe: bool = False           # the user's own strobe: the warden lets it flash
    own_laser: bool = False            # the owner's own laser: the warden lets it shine
    dark_beat: bool = False            # a blinking laser in its dark half (engine.to_dmx)
    look: str | None = None            # which of the approved looks a laser shows (None: the first)
    gobo: str | None = None
    laser_only: bool = False
    music_strobe: bool = False


@dataclass
class Ctx:
    rig: object
    frame: dict[str, FixtureState]
    params: dict
    bar: float
    item: object
    motion_bar: float | None = None    # the live mixer's movement clock (Występ: movement rate); None = bar
    motion_size: float = 1.0           # the live mixer's movement size
    seconds_per_bar: float | None = None   # the track's tempo (a fragment played faster than it was made)


def color(value) -> tuple[float, float, float]:
    if value is None:
        return WHITE
    text = value.lstrip("#")
    return tuple(int(text[i:i + 2], 16) / 255 for i in (0, 2, 4))


def deal(lamps, colours):
    """(lamp, colour) pairs; with more lamps than colours the colours go round again."""
    return zip(lamps, cycle(colours)) if colours else ()


def _set(ctx: Ctx, key: str, level: float, rgb=WHITE, target=None, strobe_hz: float = 0.0) -> None:
    state = ctx.frame[key]
    state.intensity = float(level)
    state.color = tuple(rgb)
    state.strobe_hz, state.own_strobe = strobe_hz, False
    state.music_strobe = False
    if target is not None:
        state.target = target


def _named_target(ctx: Ctx, name: str, head: str) -> tuple[float, float, float]:
    return named_target(ctx.rig, name, head)


def named_target(rig, name: str, head: str) -> tuple[float, float, float]:
    zone = rig.layout["crowd_zone"]
    cx, cy = rig.crowd_center()
    if name == "console":
        return (*rig.console(), CONSOLE_Z)
    if name == "centre":
        return (cx, cy, 0.0)
    if name == "left":
        return (zone["x1"] + (zone["x2"] - zone["x1"]) / 4, cy, 0.0)
    if name == "right":
        return (zone["x1"] + 3 * (zone["x2"] - zone["x1"]) / 4, cy, 0.0)
    if name == "up":
        hx, hy, _ = rig.fixtures[head].pos
        room = rig.layout["room"]
        dx, dy = room["width_m"] / 2 - hx, room["depth_m"] / 2 - hy
        length = math.hypot(dx, dy) or 1.0
        return (hx + dx / length, hy + dy / length, room["ceiling_m"])
    raise KeyError(f"nieznany cel „{name}”")


def palette(ctx: Ctx) -> None:
    """Colours of the pars and the heads; `target` ("pars", "heads", default "all") limits it to one group."""
    p = ctx.params
    target = p.get("target", "all")
    if target in ("all", "pars"):
        for key, value in deal(PARS, p["par_colors"]):
            _set(ctx, key, p["par_level"], color(value))
    if target in ("all", "heads"):
        for key, value in deal(HEADS, p["head_colors"]):
            _set(ctx, key, p["head_level"], color(value))


def circle(ctx: Ctx) -> None:
    p = ctx.params
    cx, cy = p.get("center") or ctx.rig.crowd_center()
    radius = p.get("radius_m", 0.8) * ctx.motion_size
    beats = ((ctx.bar if ctx.motion_bar is None else ctx.motion_bar) - 1.0) * 4
    for index, key in enumerate(HEADS):
        angle = beats * 2 * math.pi / p.get("period_beats", 8) + index * math.pi / 2
        target = (cx + radius * math.cos(angle), cy + radius * math.sin(angle), 0.0)
        _set(ctx, key, p["levels"][index % len(p["levels"])], color(p["colors"][index % len(p["colors"])]), target)


def hit(ctx: Ctx) -> None:
    for key in ctx.params["fixtures"]:
        _set(ctx, key, ctx.params.get("level", 1.0), color(ctx.params.get("color")))


def strobe(ctx: Ctx) -> None:
    from .show import own_strobe
    for key in ctx.params["fixtures"]:
        _set(ctx, key, ctx.params.get("level", 1.0), color(ctx.params.get("color")),
             strobe_hz=ctx.params.get("hz", 8.0))
        ctx.frame[key].own_strobe = ctx.item is not None and own_strobe(ctx.item)


def spot(ctx: Ctx) -> None:
    for key in ctx.params["heads"]:
        _set(ctx, key, ctx.params.get("level", 0.8), color(ctx.params.get("color")),
             _named_target(ctx, ctx.params["target"], key))


def blackout(ctx: Ctx) -> None:
    for key in ctx.frame:
        _set(ctx, key, 0.0)
        ctx.frame[key].uv = 0.0


def laser(ctx: Ctx) -> None:
    from .show import own_laser
    blink = ctx.params.get("blink")                    # lit in the first half of every so many bars, on the beat
    lit = not blink or ((ctx.bar - 1) / blink + 1e-6) % 1 < 0.5
    _set(ctx, ctx.params["laser"], ctx.params.get("level", 1.0), color(ctx.params.get("color")))
    state = ctx.frame[ctx.params["laser"]]
    state.dark_beat = not lit
    state.look, state.own_laser = ctx.params.get("look"), ctx.item is not None and own_laser(ctx.item)
    state.laser_only = ctx.params.get("laser_only") is True


def uv(ctx: Ctx) -> None:
    """The big pars glow in UV, whatever else they do."""
    for key in ctx.frame:
        if ctx.rig.fixtures[key].kind == "par_uv":
            ctx.frame[key].uv = float(ctx.params.get("level", 1.0))


def fog(ctx: Ctx) -> None:
    """A puff of smoke, only from the user's own blocks (show.validate keeps it short)."""
    if ctx.rig.fog:
        _set(ctx, ctx.rig.fog, ctx.params.get("level", 1.0))


def fade(ctx: Ctx) -> None:
    """The "Jasność" block sets no lamp itself: the engine scales what the other items gave (engine._fade_levels)."""


from .moves import move  # noqa: E402  (moves imports helpers from here lazily)

def stage_scene(ctx: Ctx) -> None:
    from .dynamics import paint
    paint(ctx)

def home(ctx: Ctx) -> None:
    """A block for the home lamps lights no stage lamp (home_show.HomeShow plays it)."""


EFFECTS: dict[str, Callable[[Ctx], None]] = {
    "palette": palette, "circle": circle, "hit": hit, "strobe": strobe,
    "spot": spot, "blackout": blackout, "laser": laser, "move": move, "fade": fade, "home": home, "uv": uv, "fog": fog,
    "stage_scene": stage_scene,
}


def _autoloop(ctx: Ctx) -> None:
    from .generate import autoloop_effect
    autoloop_effect(ctx)


EFFECTS["autoloop"] = _autoloop


def _fragment(ctx: Ctx) -> None:
    from .fragments import fragment
    fragment(ctx)


EFFECTS["fragment"] = _fragment

