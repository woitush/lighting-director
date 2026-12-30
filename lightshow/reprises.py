"""Reprise direction for recognized musical returns, applied to existing automatic blocks."""

from __future__ import annotations

import copy
from dataclasses import replace

from .hearing import same_music
from .show import Item, Show

_LEVELS = (
    {"pars": 0.68, "heads": 0.42, "cob": 0.2},
    {"pars": 0.82, "heads": 0.76, "cob": 0.45},
    {"pars": 1.0, "heads": 1.0, "cob": 1.0},
)
_IDENTITY = ("palette", "colors", "phrase", "pars_level", "heads_level", "level")


def _overlaps(a: float, b: float, start: float, end: float) -> bool:
    return a < end and start < b


def _automatic_drops(show: Show, heard_bars: float, *, manual=False) -> dict[tuple[int, int], list[tuple[int, Item]]]:
    protected = [(i.start_bar, i.end_bar) for i in show.items
                 if any(i.params.get(key) for key in ("own", "pinned", "director_scope")) and i.layer == "auto"]
    if not manual:
        protected += [(i.start_bar, i.end_bar) for i in show.items if i.layer != "auto"]
    protected += [(b["start_bar"], b["end_bar"]) for b in show.track.get("style_blocks") or []]
    protected += [(b["start"], b["end"]) for b in show.track.get("director_pins") or []]
    patterns = sorted(
        ((index, item) for index, item in enumerate(show.items)
         if item.layer == "auto" and item.effect == "autoloop"),
        key=lambda pair: pair[1].start_bar,
    )
    drops = {}
    for section in show.track.get("sections") or []:
        start, end = section["start_bar"], section["end_bar"]
        if section["kind"] != "drop" or not 1 <= start < end <= heard_bars + 1 or not manual and end - start < 4:
            continue
        if not manual and (int(start) != start or int(end) != end):
            continue
        if not manual:
            start, end = int(start), int(end)
        if any(_overlaps(start, end, a, b) for a, b in protected):
            continue
        blocks = [(idx, item) for idx, item in patterns if _overlaps(start, end, item.start_bar, item.end_bar)]
        if not blocks or any(not isinstance(item.params.get("loop"), dict) for _, item in blocks):
            continue
        edges = [item.start_bar for _, item in blocks] + [end]
        if edges[0] == start and all(item.end_bar == edge for (_, item), edge in zip(blocks, edges[1:])):
            drops[(start, end)] = blocks
    return dict(sorted(drops.items()))


def _same_size(a: tuple[int, int], b: tuple[int, int]) -> bool:
    short, long = sorted((a[1] - a[0], b[1] - b[0]))
    return short >= 0.75 * long


def _families(heard: dict, drops: list[tuple[int, int]]) -> list[list[int]]:
    """Keep the first musical occurrence as the identity of a series of returns."""
    groups: dict[int, list[int]] = {}
    for index, drop in enumerate(drops):
        root = next((first for first in groups
                     if _same_size(drops[first], drop) and same_music(heard, [drops[first], drop])[1] == 0), index)
        groups.setdefault(root, []).append(index)
    return [family for family in groups.values() if len(family) > 1]


def _identity(loop: dict, start: float) -> dict:
    identity = {key: copy.deepcopy(loop[key]) for key in _IDENTITY if key in loop}
    if loop.get("palette_b") and ((start - 1) // 4) % 2:
        identity["palette"] = loop["palette_b"]
    return identity


def _stage(item: Item, identity: dict, level: int, start: float) -> Item:
    params = copy.deepcopy(item.params)
    loop = params["loop"]
    for key in (*_IDENTITY, "palette_b"):
        loop.pop(key, None)
    loop.update(copy.deepcopy(identity))
    if phrase := loop.get("phrase"):
        phrase["skip"] = phrase.get("skip", 0) + item.start_bar - start
    if level == 0:
        loop["pars"] = "static"
        loop["heads"] = loop["heads"] | {"position": "center", "motion": "stop"}
    elif level == 1:
        loop["pars"] = "breathe"
        loop["heads"] = loop["heads"] | {"position": "crossed", "motion": "pan", "phase": "mirror",
                                         "size": "small", "cycle": 2, "step": False}
    elif level == 2:
        loop["pars"] = "static"
        loop["heads"] = loop["heads"] | {"position": "fan", "motion": "pan", "phase": "wave",
                                         "size": "medium", "cycle": 2, "step": False}
    # COBs may already accent these sections, but the reprise never adds to their pattern.
    params.update(loop=loop, reprise_levels=dict(_LEVELS[level]))
    return replace(item, params=params)


def stage_reprises(show: Show, heard: dict | None) -> tuple[Show, list[dict]]:
    """Return a staged copy and describe each group, or the original if nothing can change.

    Drop sections need evidence from the track's melody analysis, complete automatic blocks,
    and no manual or pinned material. Only the automatic patterns change.
    """
    if not heard or not heard.get("notes") or not heard.get("melody"):
        return show, []
    heard_bars = min(len(heard["notes"]), len(heard["melody"]))
    blocks = _automatic_drops(show, heard_bars)
    drops = list(blocks)
    if len(drops) < 2:
        return show, []
    return _stage_groups(show, blocks, [[drops[index] for index in family] for family in _families(heard, drops)])


def linked_reprises(show: Show, starts: set[float]) -> tuple[Show, list[dict]]:
    """Use the selected drops as repeated sections. Manual and imported material stays above the automation."""
    blocks = _automatic_drops(show, float("inf"), manual=True)
    drops = [drop for drop in blocks if drop[0] in starts]
    if len(drops) != len(starts):
        raise ValueError("jeden z dropów ma przypięty lub zmieniony automat. Wybierz inny drop lub usuń przypięcie")
    changed, groups = _stage_groups(show, blocks, [drops])
    links = [group for group in show.track.get("reprise_links", []) if starts.isdisjoint(group)]
    return replace(changed, track=show.track | {"reprise_links": [*links, sorted(starts)]}), groups


def restore_links(show: Show, groups) -> Show:
    for group in groups:
        eligible = {start for start, _ in _automatic_drops(show, float("inf"), manual=True)}
        starts = set(group) & eligible
        if len(starts) >= 2:
            show, _ = linked_reprises(show, starts)
    return show


def _stage_groups(show, blocks, families):
    items, groups = list(show.items), []
    for drops in families:
        earliest = drops[0]
        identity = _identity(blocks[earliest][0][1].params["loop"], earliest[0])
        occurrences = []
        for order, bounds in enumerate(drops):
            level = 0 if order == 0 else 2 if order == len(drops) - 1 else 1
            for idx, item in blocks[bounds]:
                items[idx] = _stage(item, identity, level, bounds[0])
            occurrences.append({"start_bar": bounds[0], "end_bar": bounds[1],
                                "role": ("first", "return", "finale")[level]})
        groups.append({"start_bar": earliest[0], "end_bar": earliest[1], "occurrences": occurrences})
    return (replace(show, items=items), groups) if groups else (show, [])
