"""Generator: track sections (lightshow.analysis) -> a show on the "auto" layer.

Each section gets autoloops from a list that suits it (calm for intro/break/outro,
moving for groove, hard for drops), changing every 16-bar phrase. A build-up
brightens and its heads speed up; each drop lands with a COB hit and, where the
style allows and the strobe rules permit, one strobe beat just before it.
Consecutive drops never share an autoloop; the last drop gets the style's finale.
The same track and style always give the same show (the choice is seeded by the track).
"""

from __future__ import annotations

import colorsys
import copy
import random

from .analysis import Section, track_slug
from .autoloops import PHRASE_BARS, render_autoloop
from .effects import COBS, HEADS, PARS, Ctx, FixtureState, color
from .grid import Grid
from .settings import LASERS
from .show import STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS, Item, Show

_CALM = ["Ice Drift", "Amber Glow", "Deep Red Calm", "Teal Waves", "Violet Haze", "Cyan Float", "Slow Split", "Lime Mist"]
_BUILD = ["Pink Pulse", "Amber Beat", "Ice Step", "Red Blue Bounce", "Cyan Chase"]
STYLES = {
    "bigroom": {"intro": _CALM, "break": _CALM, "outro": _CALM,
                "groove": ["Pink Pulse", "Red Blue Bounce", "Amber Beat", "Cyan Chase", "Lime Jump", "Violet Swing"],
                "build": _BUILD,
                "drop": ["Chase Storm", "Pink Fire", "Strobe Drop", "Lime Rush", "Amber Blaze", "Ice Storm", "Red Alert"],
                "finale": "Full Power", "strobe": True},
    "techno": {"intro": ["Deep Red Calm", "Ice Drift", "Violet Haze", "Cyan Float"], "break": ["Deep Red Calm", "Ice Drift"],
               "outro": ["Deep Red Calm", "Ice Drift"],
               "groove": ["Red Hit", "Ice Step", "Cyan Chase", "Deep Pulse", "Cyan Steps"],
               "build": ["Ice Step", "Red Blue Bounce", "Cyan Chase"],
               "drop": ["Red Alert", "Ice Storm", "Chase Storm", "Red Ping"], "finale": "Strobe Drop", "strobe": True},
    "disco": {"intro": ["Amber Glow", "Teal Waves", "Lime Mist"], "break": ["Amber Glow", "Violet Haze", "Teal Waves"],
              "outro": ["Amber Glow", "Teal Waves"],
              "groove": ["Disco Ice", "Sparkle Teal", "Warm Sweep", "Magenta Rain", "Violet Swing", "Lime Jump"],
              "build": ["Amber Beat", "Pink Pulse"],
              "drop": ["Pink Fire", "Lime Rush", "Amber Blaze", "Mixed Split", "Disco Ice"], "finale": "Pink Fire",
              "strobe": False},
}
# How each kind of section sits: levels, head speed (bars per cycle, None = as the loop has it), COB, ramp.
_FEEL = {
    "intro":  {"pars_level": 0.5, "heads_level": 0.5, "cycle": 4, "cob": "off"},
    "groove": {"pars_level": 0.8, "heads_level": 0.7, "cycle": None, "cob": None},
    "break":  {"pars_level": 0.35, "heads_level": 0.45, "cycle": 4, "cob": "off"},
    "build":  {"pars_level": 0.9, "heads_level": 0.8, "cycle": 1, "cob": "build"},
    "drop":   {"pars_level": 1.0, "heads_level": 0.9, "cycle": None, "cob": "hit1"},
    "outro":  {"pars_level": 0.6, "heads_level": 0.5, "cycle": 4, "cob": "off", "ramp": [1.0, 0.25]},
}
HIT_BARS = 0.25
STROBE_HZ = 10.0


def styles() -> list[str]:
    """The styles there are now; "mój" once it was learned from the owner's shows."""
    from .mystyle import NAME, newest
    from .presets import names
    return [*STYLES, *([NAME] if newest() else []), *names()]


def loops_by_name(bank: dict) -> dict[str, dict]:
    return {loop["name"]: loop for loops in bank.values() for loop in loops if loop}


def shaped(loop: dict, kind: str, cycle=None) -> dict:
    feel = _FEEL[kind]
    out = copy.deepcopy(loop)
    out["pars_level"], out["heads_level"], out["strobe"] = feel["pars_level"], feel["heads_level"], "off"
    if feel["cob"] is not None:
        out["cob"] = feel["cob"]
    if cycle or feel["cycle"]:
        out["heads"]["cycle"] = cycle or feel["cycle"]
    return out


LASER_EVERY = 8           # bars between the automation's laser accents in a drop; each lasts one bar


def _accents(show: Show, sections: list[Section], rig, calm: bool = False) -> Show:
    """What every style gets: UV in the breaks, a held breath before a drop, short lasers on the drops (only looks the
    owner approved, none in a calm style). Never smoke: that is the owner's hand."""
    looks: dict[str, list] = {}
    for entry in rig.cal["lasers"]["approved"]:
        looks.setdefault(entry["laser"], []).append(entry.get("name"))
    turn = {key: 0 for key in looks}
    items = show.items
    first, second = LASERS[0] if LASERS else None, LASERS[1] if len(LASERS) > 1 else None      # they take turns

    def laser(key: str | None, a: float, b: float) -> None:
        if key in looks and b > a:
            look = looks[key][turn[key] % len(looks[key])]
            turn[key] += 1
            items.append(Item("auto", "laser", a, b, {"laser": key} | ({"look": look} if look else {})))
    drops = [s for s in sections if s.kind == "drop"]
    for before, section in zip([None, *sections], sections):
        a, b = section.start_bar, section.end_bar
        if section.kind == "break":
            items.append(Item("auto", "uv", a, b, {"level": 0.8}))
        if section.kind != "drop":
            continue
        if before is not None and before.kind == "build" and a - before.start_bar >= 4 and not calm:
            items[:] = [part for i in items for part in _breath(i, a - 1, a)]
            items.append(Item("auto", "uv", a - 1, a, {"level": 1.0}))
        if calm:
            continue
        if section is drops[-1]:
            laser(first, a, min(b, a + 2)); laser(second, a, min(b, a + 2))
        else:
            laser(first, a, min(b, a + 1)); laser(second, a + 1, min(b, a + 2))
        for n, bar in enumerate(range(a + LASER_EVERY, b - 1, LASER_EVERY)):
            laser((second, first)[n % 2], bar, bar + 1)
    return show


def _breath(item: Item, start: float, end: float) -> list[Item]:
    """An automatic pattern with one bar of it held down to a fifth."""
    if item.layer != "auto" or item.effect != "autoloop" or item.end_bar <= start or item.start_bar >= end:
        return [item]
    out = [Item(item.layer, item.effect, item.start_bar, start, part_params(item, item.start_bar, start))] if item.start_bar < start else []
    a, b = max(item.start_bar, start), min(item.end_bar, end)
    held = part_params(item, a, b)
    held["ramp"] = [0.3 * v for v in held.get("ramp", [1.0, 1.0])]
    out.append(Item(item.layer, item.effect, a, b, held))
    if item.end_bar > end:
        out.append(Item(item.layer, item.effect, end, item.end_bar, part_params(item, end, item.end_bar)))
    return out


def generate(track_path: str, sections: list[Section], grid: Grid, rig, bank: dict, style: str | None = None,
             keep_clear: list | None = None, blocks: list[dict] | None = None, specs: dict | None = None) -> Show:
    """keep_clear: (start, end) bars of strobes already in the show (yours); no auto strobe goes near them.
    Without a style it is "mój", and "bigroom" where that was not learned or has nothing for this tempo.
    blocks: other styles for stretches of the track, [{"style", "start_bar", "end_bar"}, ...] (check_blocks).
    specs: the presets as the show remembers them; without one it is taken as it is now."""
    from . import presets
    if blocks:
        return _mixed(generate(track_path, sections, grid, rig, bank, style, keep_clear, specs=specs), blocks,
                      lambda name: generate(track_path, sections, grid, rig, bank, name, keep_clear, specs=specs))
    show = _patterns(track_path, sections, grid, rig, bank, style, keep_clear, specs)
    spec = None if show.track["style"] in STYLES else presets.get(show.track["style"], specs)
    return _accents(show, sections, rig, calm=bool(spec) and spec["blink"] == "rare")


def _patterns(track_path: str, sections: list[Section], grid: Grid, rig, bank: dict, style: str | None, keep_clear, specs) -> Show:
    """The style's own part: which pattern plays in which section."""
    from . import mystyle, presets
    if style is None:                                      # nobody chose one: the owner's own, if it can be made
        try:
            return mystyle.compose(track_path, sections, grid, keep_clear)
        except (ValueError, KeyError, TypeError, IndexError):
            style = "bigroom"
    if style == mystyle.NAME:
        return mystyle.compose(track_path, sections, grid, keep_clear)
    spec = None if style in STYLES else presets.get(style, specs)
    if spec and spec["base"] == mystyle.NAME:
        return _dressed(mystyle.compose(track_path, sections, grid, keep_clear, spec=spec, label=style), spec)
    if style not in STYLES and not spec:
        raise ValueError(f"nieznany styl „{style}”")
    st, loops = STYLES[spec["base"]] | {"strobe": spec["strobe"]} if spec else STYLES[style], loops_by_name(bank)
    rng = random.Random(track_slug(track_path) + style)
    order = {kind: rng.sample(st[kind], len(st[kind])) for kind in ("intro", "groove", "break", "build", "drop", "outro")}
    used = {kind: 0 for kind in order}

    def pick(kind: str, avoid: str | None = None) -> dict:
        names = order[kind]
        for _ in range(len(names)):
            name = names[used[kind] % len(names)]
            used[kind] += 1
            if name != avoid or len(names) == 1:
                return loops[name]
        return loops[names[0]]

    items: list[Item] = []
    drops = [s for s in sections if s.kind == "drop"]
    last_drop_loop, last_strobe_end = None, -1e9
    for section in sections:
        a, b, kind = section.start_bar, section.end_bar, section.kind
        if kind == "build":
            half = a + max(1, (b - a) // 2)
            loop = pick("build")
            items.append(Item("auto", "autoloop", a, half, {"loop": shaped(loop, kind, 1), "ramp": [0.4, 0.7]}))
            if half < b:
                items.append(Item("auto", "autoloop", half, b, {"loop": shaped(loop, kind, 0.5), "ramp": [0.7, 1.0]}))
            continue
        if kind == "drop":
            finale = section is drops[-1]
            loop = loops[st["finale"]] if finale else pick("drop", avoid=last_drop_loop)
            last_drop_loop = loop["name"]
            items.append(Item("auto", "autoloop", a, b, {"loop": shaped(loop, kind)}))
            items.append(Item("auto", "hit", a, a + HIT_BARS, {"fixtures": [*COBS, *PARS], "color": "#ffffff"}))
            fits = grid.seconds_at(a) - grid.seconds_at(a - HIT_BARS) <= STROBE_MAX_SECONDS
            near_yours = any(not (a - HIT_BARS >= e + STROBE_MIN_GAP_BARS or s >= a + STROBE_MIN_GAP_BARS)
                             for s, e in keep_clear or [])
            if st["strobe"] and fits and not near_yours and a - HIT_BARS - last_strobe_end >= STROBE_MIN_GAP_BARS:
                items.append(Item("auto", "strobe", a - HIT_BARS, a,
                                  {"fixtures": [*PARS, *COBS], "hz": STROBE_HZ, "color": "#ffffff"}))
                last_strobe_end = a
            continue
        start = a
        while start < b:                                   # a new autoloop every phrase
            end = min(b, start + PHRASE_BARS)
            params = {"loop": shaped(pick(kind), kind)}
            if "ramp" in _FEEL[kind]:
                r0, r1 = _FEEL[kind]["ramp"]
                params["ramp"] = [r0 + (r1 - r0) * (start - a) / (b - a), r0 + (r1 - r0) * (end - a) / (b - a)]
            items.append(Item("auto", "autoloop", start, end, params))
            start = end
    track = {"path": track_path, "style": style,
             "sections": [{"kind": s.kind, "start_bar": s.start_bar, "end_bar": s.end_bar} for s in sections]}
    show = Show(track=track, grid=grid, items=items)
    return _dressed(show, spec) if spec else show


def _dressed(show: Show, spec: dict) -> Show:
    """A show of a preset's base style with what the preset changes in it (presets.py)."""
    from .presets import PARS as BLINKING, SIZE
    show.items = [i for i in show.items if (i.effect != "strobe" or spec["strobe"]) and (i.effect != "hit" or spec["hit"])]
    heads = {k: spec[k] for k in ("motion", "cycle", "position") if spec[k] is not None}
    if spec["cycle"] is not None:
        heads["size"] = SIZE[spec["cycle"]]
    for n, item in enumerate(i for i in show.items if i.effect == "autoloop"):
        loop = item.params["loop"]
        loop["heads"] = loop["heads"] | heads
        if spec["level"] < 1:
            loop["level"] = spec["level"]
        if spec["colors"]:
            loop["colors"] = spec["colors"]
        if not loop.get("phrase") and spec["blink"] in BLINKING:
            loop["pars"] = BLINKING[spec["blink"]][n % len(BLINKING[spec["blink"]])]
    return show


# ---- different styles in one track

def check_blocks(blocks: list[dict], bars: int, specs: dict | None = None) -> list[dict]:
    """The style blocks in order; ValueError when they overlap, leave the track or name an unknown style."""
    known, out = [*styles(), *(specs or {})], []
    for b in sorted(blocks, key=lambda b: b["start_bar"]):
        if b["style"] not in known:
            raise ValueError(f"nieznany styl „{b['style']}”")
        if not 1 <= b["start_bar"] < b["end_bar"] <= bars + 1:
            raise ValueError("klocek stylu musi mieć co najmniej takt i mieścić się w utworze")
        if out and out[-1]["end_bar"] > b["start_bar"]:
            raise ValueError("klocki stylu nie mogą na siebie zachodzić")
        out.append({"style": b["style"], "start_bar": int(b["start_bar"]), "end_bar": int(b["end_bar"])})
    return out


def put_block(blocks: list[dict], new: dict) -> list[dict]:
    """The blocks with a new one on top: what it covers of the others is cut away."""
    a, b, out = new["start_bar"], new["end_bar"], []
    for old in blocks:
        out += [old | {"start_bar": x, "end_bar": y} for x, y in ((old["start_bar"], min(old["end_bar"], a)), (max(old["start_bar"], b), old["end_bar"])) if y > x]
    return sorted([*out, new], key=lambda s: s["start_bar"])


def _mixed(base: Show, blocks: list[dict], make) -> Show:
    """Every style is made for the whole track and cut to its blocks, so stretching a block shows more of the same show."""
    end = max([s["end_bar"] for s in base.track["sections"]] or [1])
    parts, at = [], 1
    for b in blocks:
        parts += [(None, at, b["start_bar"]), (b["style"], b["start_bar"], min(end, b["end_bar"]))]
        at = b["end_bar"]
    shows, items = {None: base}, []
    for style, a, b in [*parts, (None, at, end)]:
        if b <= a:
            continue
        if style not in shows:
            shows[style] = make(style)
        items += [cut for i in shows[style].items if (cut := _cut_to(i, a, b))]
    items.sort(key=lambda i: i.start_bar)
    free, kept = -1e9, []
    for item in items:                                     # two styles' strobes may meet: the gap stays
        if item.effect == "strobe":
            if item.start_bar < free:
                continue
            free = item.end_bar + STROBE_MIN_GAP_BARS
        kept.append(item)
    base.items = kept
    return base


def _cut_to(item: Item, a: float, b: float) -> Item | None:
    """The part of an automatic block between bars a and b, playing exactly as it did there."""
    start, end = max(item.start_bar, a), min(item.end_bar, b)
    if end <= start or item.effect not in ("autoloop", "uv") and item.start_bar < a:       # half an accent is no accent
        return None
    return Item(item.layer, item.effect, start, end, part_params(item, start, end))


def part_params(item: Item, start: float, end: float) -> dict:
    """The params of the part of an automatic block between two bars inside it, so that it plays as it did there."""
    params = copy.deepcopy(item.params)
    if item.effect == "stage_scene":
        elapsed, length = params.get("phase_window", (0.0, item.end_bar - item.start_bar))
        params["phase_window"] = [elapsed + start - item.start_bar, length]
    if "ramp" in params:
        r0, r1 = params["ramp"]
        at = lambda bar: r0 + (r1 - r0) * (bar - item.start_bar) / (item.end_bar - item.start_bar)
        params["ramp"] = [at(start), at(end)]
    if item.effect == "autoloop" and params["loop"].get("phrase") and start > item.start_bar:
        params["loop"]["phrase"]["skip"] = params["loop"]["phrase"].get("skip", 0) + start - item.start_bar
    return params


KEPT = ("lanes", "auto_mute", "style_blocks", "sense", "beats", "home", "contrast", "auto_strobe_music", "staged_dynamics")


def remake(show: Show, sections: list[Section], rig, bank: dict, style: str | None = None, blocks: list[dict] | None = None,
           refresh=()) -> Show:
    """The show with its automation made again; the owner's blocks stay. `blocks`: new style blocks (None: as they were).
    Presets stay as the show remembers them, but for those in `refresh`, which are taken as they are now."""
    from . import presets
    specs = {k: v for k, v in (show.track.get("presets") or {}).items() if k not in refresh or k not in presets.everything()}
    style = style or show.track.get("style") or "bigroom"
    mine = [i for i in show.items if i.layer == "reczne"]
    sections = sorted(sections, key=lambda s: s.start_bar)       # the last one is the end of the track
    end = sections[-1].end_bar if sections else 1
    blocks = show.track.get("style_blocks") or [] if blocks is None else blocks
    blocks = check_blocks([b | {"end_bar": min(end, b["end_bar"])} for b in blocks if b["start_bar"] < end], end - 1, specs)
    fresh = generate(show.track["path"], sections, show.grid, rig, bank, style,
                     keep_clear=[(i.start_bar, i.end_bar) for i in mine if i.effect == "strobe"], blocks=blocks, specs=specs)
    track = fresh.track | {k: v for k, v in show.track.items() if k in KEPT}
    track.pop("style_blocks", None)
    used = {n: spec for n in dict.fromkeys([style, *(b["style"] for b in blocks)]) if (spec := presets.get(n, specs))}
    from .director import keep_pinned
    result = Show(track | ({"style_blocks": blocks} if blocks else {}) | ({"presets": copy.deepcopy(used)} if used else {}), show.grid, fresh.items + mine)
    if result.track.get("staged_dynamics") is True:
        from .dynamics import plan
        plan(result, rig)
    result = keep_pinned(show, result, rig)
    if links := show.track.get("reprise_links"):
        from .reprises import restore_links
        result = restore_links(result, links)
    return result


def _recolor(painted: dict[str, FixtureState], colors: list[str]) -> None:
    """The preset's colours instead of the pattern's: lamps of one colour stay together, and where the pattern changes
    colour these change too. The COBs are white lamps."""
    chosen = [color(c) for c in colors]
    for key, state in painted.items():
        if key not in COBS and state.intensity > 0:
            hue, sat, _ = colorsys.rgb_to_hsv(*state.color)
            state.color = chosen[(int(hue * 6 + 0.5) % 6 if sat > 0.2 else 0) % len(chosen)]


def autoloop_effect(ctx: Ctx) -> None:
    """Effect: paint an autoloop over the frame, optionally ramped in level across the item."""
    loop = ctx.params["loop"] | {"strobe": "off"}          # strobes are separate, checked show items
    painted = render_autoloop(loop, ctx.rig, ctx.bar, 0.0, ctx.motion_bar, ctx.motion_size)
    if loop.get("phrase"):                                 # the owner's own pattern; the loop only moves the heads
        from .mystyle import paint
        paint(loop["phrase"], painted, ctx.bar - (ctx.item.start_bar if ctx.item is not None else 1.0))
    if loop.get("colors"):
        _recolor(painted, loop["colors"])
    scale = loop.get("level", 1.0)
    ramp, item = ctx.params.get("ramp"), ctx.item
    if ramp and item is not None and item.end_bar > item.start_bar:
        f = min(1.0, max(0.0, (ctx.bar - item.start_bar) / (item.end_bar - item.start_bar)))
        scale *= ramp[0] + (ramp[1] - ramp[0]) * f
    reprise = ctx.params.get("reprise_levels") or {}
    for key, state in painted.items():
        if key in ctx.frame and (state.intensity > 0 or state.target is not None):
            group = "pars" if key in PARS else "heads" if key in HEADS else "cob" if key.startswith("cob") else None
            state.intensity *= scale * reprise.get(group, 1.0)
            ctx.frame[key] = state
