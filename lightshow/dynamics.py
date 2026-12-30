"""Deliberate changes of silhouette around musical sections, layered below the owner's cues."""

from __future__ import annotations

import math

from .effects import HEADS, color
from .settings import LASERS
from .moves import base_direction, move_direction
from .show import Item

NAMES = {"intro": "Pokój budzi się", "dark": "Cisza i ciemność", "heads": "Same głowy",
         "pillars": "Słupy na wejściu", "crossing": "Skrzyżowanie wiązek"}


def plan(show, rig, *, enabled=True):
    """Rebuild cues from section boundaries. Saved shows opt in by their track setting."""
    show.items[:] = [i for i in show.items if i.effect != "stage_scene"]
    show.track["staged_dynamics"] = enabled
    if not enabled:
        return show
    sections = show.track.get("sections") or []
    approved = {entry.get("laser") for entry in rig.cal["lasers"]["approved"]}
    drop_count = sum(section["kind"] == "drop" for section in sections)
    drop_index = 0
    for index, section in enumerate(sections):
        a, b = section["start_bar"], section["end_bar"]
        span, kind = b - a, section["kind"]
        following = sections[index + 1]["kind"] if index + 1 < len(sections) else None
        previous = sections[index - 1]["kind"] if index else None

        def cue(pattern, start, end, **params):
            if end > start:
                show.items.append(Item("auto", "stage_scene", start, end, {"pattern": pattern, "label": NAMES[pattern], **params}))

        if kind == "intro" and span >= 4:
            cue("intro", a, b)
        elif kind == "break" and span >= 2:
            cue("dark", a, a + min(0.5, span / 8))
            cue("heads", a + min(0.5, span / 8), a + min(8, span * 0.7))
        elif kind == "build" and following == "drop" and span >= 4:
            cue("crossing", b - min(4, span / 2), b - 0.5)
            prepare = "pillar_pairs" if drop_index % 2 == 1 else "cross_fan"
            cue("dark", b - 0.5, b, prepare=prepare)
        elif kind == "drop":
            drop_index += 1
            if span >= 6 and (previous != "build" or drop_index % 2 == 0):
                cue("pillars", a + 0.25, a + min(1.5, span / 3))
            lasers = [i for i in show.items if i.layer == "auto" and i.effect == "laser"
                      and not i.params.get("own") and a <= i.start_bar < b]
            if not lasers or span < 6:
                continue
            selected = {id(i) for i in lasers}
            show.items[:] = [i for i in show.items if id(i) not in selected]
            # One brief punctuation mark on the first and final drops, after the initial stage hit.
            if drop_index in (1, drop_count):
                by_preference = LASERS if drop_index == 1 else tuple(reversed(LASERS))
                source = next((i for key in by_preference if key in approved
                               for i in lasers if i.params["laser"] == key), None)
                if source is not None:
                    start = a + 2.75
                    show.items.append(Item("auto", "laser", start, start + 0.25,
                                           source.params | {"laser_only": True, "dark_lead": 1}))
    return show


def paint(ctx):
    """Render a scene over the current automatic looks; leave fixture positions ready through the dark."""
    item, scene = ctx.item, ctx.params["pattern"]
    if item is None:
        return
    elapsed, length = ctx.params.get("phase_window", (0.0, item.end_bar - item.start_bar))
    begin, end = item.start_bar - elapsed, item.start_bar - elapsed + length
    part = min(1.0, max(0.0, (ctx.bar - begin) / (end - begin)))
    head_keys = sorted(HEADS, key=lambda key: ctx.rig.fixtures[key].pos[:2])
    lit_from = max(0.0, (part - 0.38) / 0.62)
    if scene == "intro":
        for key, state in ctx.frame.items():
            kind = ctx.rig.fixtures[key].kind
            gain = (lit_from ** 1.6 if kind == "head" else max(0.0, (part - 0.65) / 0.35)) if kind != "cob" else 0.0
            if kind in ("head", "par", "par_uv", "cob"):
                state.intensity *= gain
                state.uv *= gain
        return
    for key, state in ctx.frame.items():
        kind = ctx.rig.fixtures[key].kind
        if kind in ("par", "par_uv", "head", "cob"):
            factor = 0.26 * part if scene == "crossing" and kind in ("par", "par_uv") else 0.0
            state.intensity *= factor
            state.uv = state.strobe_hz = 0.0
            state.music_strobe = state.own_strobe = False
    if scene == "dark":
        position = ctx.params.get("prepare")
        if position:
            for key in head_keys:
                pos = ctx.rig.fixtures[key].pos
                ctx.frame[key].target = tuple(p + 5.0 * d for p, d in zip(pos, base_direction(ctx.rig, position, key)))
        return
    for index, key in enumerate(head_keys):
        f = ctx.rig.fixtures[key]
        state = ctx.frame[key]
        which = int(index >= 2)
        if scene == "heads":
            # One pair appears, then the opposite pair joins. A left/right asymmetry leaves depth in the dark.
            entry = max(0.0, min(1.0, (part - which * 0.28) / 0.19))
            lift = (0.32 + 0.68 * math.sin(math.pi * part) ** 2) * entry
            spec = {"position": "cross_fan", "motion": "tilt", "cycle": 4, "phase": "mirror", "size": "small"}
        elif scene == "pillars":
            stagger = max(0.0, min(1.0, (part - index * 0.14) * 8))
            lift = stagger * (1.0 - 0.5 * part)
            spec = {"position": "pillar_pairs", "motion": "stop", "cycle": 4, "phase": "together", "size": "small"}
        else:
            spec = {"position": "cross_fan", "motion": "stagger_sweep", "cycle": 2, "phase": "together", "size": "small"}
            lift = (0.68 + 0.25 * part) * min(1.0, part * 8)
        heading = move_direction(ctx.rig, key, spec | {"amp": ctx.motion_size},
                                 ((ctx.motion_bar or ctx.bar) - begin) * 4)
        state.target = tuple(p + 5.0 * d for p, d in zip(f.pos, heading))
        state.intensity = lift
        if state.color == (1.0, 1.0, 1.0):
            state.color = color(("#b9d8ff", "#d8b5ff")[which])
