"""Fixture ranges for local arrangement edits. The original items keep their musical phase."""

from __future__ import annotations

from dataclasses import replace

from .mixer import GROUPS
from .show import Item, Show


SAFE_EFFECTS = {"autoloop", "uv", "palette", "move", "circle", "chase", "hit"}
PIN_FIELD = "director_pins"
SCOPE_FIELD = "director_scope"


def scope_at(item: Item, bar: float) -> set[str] | None:
    """None means unrestricted, an empty set means this item is out of scope."""
    parts = item.params.get(SCOPE_FIELD)
    if parts is None:
        return None
    # Lead-in follows the first bar, just like an ordinary autoloop.
    bar = max(1.0, bar)
    return next((set(keys) for start, end, keys in parts if start <= bar < end), set())


def keys_for(rig, group: str) -> set[str]:
    if group == "scene":
        return {key for key, fixture in rig.fixtures.items() if fixture.kind not in ("laser", "fog")}
    if group not in GROUPS:
        raise ValueError("wybierz scenę, głowy, PAR-y albo COB")
    keys = set(GROUPS[group]) & rig.fixtures.keys()
    if not keys:
        raise ValueError("tej grupy nie ma w bieżącym zestawie lamp")
    return keys


def _switch(item, desired, all_keys, incoming: bool) -> Item | None:
    parts = item.params.get(SCOPE_FIELD)
    edges = {item.start_bar, item.end_bar}
    for start, end, _ in [*desired, *(parts or ())]:
        for point in (start, end):
            if item.start_bar < point < item.end_bar:
                edges.add(point)
    edges = sorted(edges)
    spans = []
    for start, end in zip(edges, edges[1:]):
        base = scope_at(item, start)
        if base is None:
            base = all_keys
        wanted = set().union(*(keys for a, b, keys in desired if a <= start < b))
        keep = sorted(base & wanted if incoming else base - wanted)
        if not keep:
            continue
        if spans and spans[-1][1] == start and spans[-1][2] == keep:
            spans[-1][1] = end
        else:
            spans.append([start, end, keep])
    if not spans:
        return None
    if parts == spans or parts is None and spans == [[item.start_bar, item.end_bar, sorted(all_keys)]]:
        return item
    return replace(item, params=item.params | {SCOPE_FIELD: spans})


def _kind_of(item: Item, show: Show) -> Item:
    if item.effect != "autoloop" or not item.params["loop"].get("phrase") or "director_kind" in item.params:
        return item
    middle = (item.start_bar + item.end_bar) / 2
    kind = next((s["kind"] for s in show.track.get("sections", []) if s["start_bar"] <= middle < s["end_bar"]), "drop")
    return replace(item, params=item.params | {"director_kind": kind})


def _exchange(before: Show, after: Show, ranges: list, all_keys: set) -> list:
    keep = lambda item: item.layer == "auto" and item.effect in SAFE_EFFECTS
    a = [_switch(_kind_of(item, before), ranges, all_keys, False) if keep(item) else item for item in before.items]
    b = [_switch(_kind_of(item, after), ranges, all_keys, True) for item in after.items if keep(item)]
    return [item for item in (*a, *b) if item is not None]


def pinned_ranges(show: Show, rig) -> list:
    return [(pin["start"], pin["end"], keys_for(rig, pin["group"])) for pin in show.track.get(PIN_FIELD, [])]


def keep_pinned(before: Show, after: Show, rig) -> Show:
    """Carry the selected stage automation through a full regeneration."""
    pins = before.track.get(PIN_FIELD)
    if not pins:
        return after
    ranges = pinned_ranges(before, rig)
    items = _exchange(after, before, ranges, keys_for(rig, "scene"))
    return Show(after.track | {PIN_FIELD: pins}, after.grid, items)


def local_change(before: Show, after: Show, rig, a: float, b: float, group: str, *, previous=None) -> Show:
    """Borrow generated stage automation for just the requested group and interval."""
    keys = keys_for(rig, group)
    pins = pinned_ranges(before, rig)
    windows = [(a, b)]
    if previous is not None:
        windows.append(previous[:2])
    start_all, end_all = min(x for x, _ in windows), max(y for _, y in windows)
    edges = {*(edge for window in windows for edge in window),
             *(edge for start, end, _ in pins for edge in (start, end) if start_all < edge < end_all)}
    edges = sorted(edges)
    ranges = [
        (start, end, keys - set().union(*(saved for x, y, saved in pins if x <= start < y)))
        for start, end in zip(edges, edges[1:]) if any(x <= start < y for x, y in windows)
    ]
    if not any(wanted for _, _, wanted in ranges):
        raise ValueError("cały wybrany odcinek jest przypięty dla tej grupy")
    items = _exchange(before, after, ranges, keys_for(rig, "scene"))
    if previous is not None:
        _, _, old_marker = previous
        # A generated strobe attached to the old entrance is removed, never copied
        # from a new automatically generated candidate. Leave all other special cues alone.
        if not any(start <= old_marker < end for start, end, _ in pins):
            items = [i for i in items if not (i.layer == "auto" and i.effect == "strobe"
                     and old_marker - .25 <= i.start_bar < old_marker + .25)]
    return Show(after.track, before.grid, items)
