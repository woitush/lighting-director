"""Local, editable cue templates fitted on either side of a musical entrance."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from uuid import uuid4

from . import fragments
from .director import keys_for, scope_at
from .effects import HEADS, PARS
from .engine import FLASH_MIN_S, _end, _muted
from .mixer import GROUPS
from .show import Item, Show


EFFECTS = {"palette", "move", "circle", "spot", "hit", "fade", "fragment"}
LIGHT = {"intensity", "color"}
ALL = LIGHT | {"target", "uv", "strobe_hz"}
STAGE_KINDS = {"par", "par_uv", "head", "cob"}


def read(file: Path) -> list[dict]:
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (ValueError, UnicodeError) as error:
        raise ValueError("biblioteka szablonów przejść jest uszkodzona") from error
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("templates"), list):
        raise ValueError("nieobsługiwany format biblioteki szablonów przejść")
    templates = data["templates"]
    if any(not isinstance(entry, dict) or not {"id", "name", "before", "after", "items"} <= entry.keys()
           for entry in templates):
        raise ValueError("biblioteka szablonów przejść jest uszkodzona")
    return templates


def summary(template: dict) -> dict:
    return {key: template[key] for key in ("id", "name", "before", "after")} | {"blocks": len(template["items"])}


def fragment_revisions(blocks: list[dict]) -> list[tuple[str, str]]:
    ids = sorted({block["params"]["fragment"] for block in blocks if block["effect"] == "fragment"})
    revisions = []
    for name in ids:
        version = fragments.revision(name)
        if version is not None:
            revisions.append((name, version))
    return revisions


def _scene_params(item: Item, params: dict, rig) -> tuple[str, dict] | None:
    params = {name: value for name, value in params.items() if name not in ("lane", "director_scope", "own", "by")}
    if item.effect == "blackout":
        # A pause from the source can dim the stage, without becoming the target's master blackout.
        return "fade", {"from": 0.0, "to": 0.0, "groups": list(GROUPS), "home": False, "label": "Pauza sceny"}
    if item.effect == "fade":
        params["groups"] = [g for g in params["groups"] if g in GROUPS]
        if not params["groups"]:
            return None
        params["home"] = False
    if item.effect == "fragment" and fragments.scene_fragment(params.get("fragment"), rig) is None:
        return None
    if any(key not in rig.fixtures or rig.fixtures[key].kind not in STAGE_KINDS
           for key in params.get("fixtures", []) + params.get("heads", [])):
        return None
    return item.effect, params


def capture(show: Show, rig, name: str, start: float, drop: float, end: float, part) -> tuple[dict, int]:
    """Store relative, cut blocks. A block crossing the entrance gets one editable piece on each side."""
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or not name.strip().isprintable():
        raise ValueError("podaj nazwę szablonu od 1 do 80 znaków")
    items, skipped = [], 0
    # Several source items can get the same start when clipped. Keep their source precedence in the template.
    for item in sorted(show.items, key=lambda i: i.start_bar):
        if item.layer != "reczne" or _muted(show, item) or item.start_bar >= end or start >= item.end_bar:
            continue
        if (item.effect not in EFFECTS and item.effect != "blackout") or item.params.get("director_scope"):
            skipped += 1
            continue
        if item.effect == "fragment" and not fragments.time_scale(item.params.get("time_scale", 1.0)):
            skipped += 1
            continue
        for a, b in ((start, drop), (drop, end)):
            left, right = max(a, item.start_bar), min(b, item.end_bar)
            if left >= right:
                continue
            block = _scene_params(item, part(item, left, right), rig)
            if block is None:
                skipped += 1
                continue
            effect, params = block
            items.append({"start": left - drop, "end": right - drop, "effect": effect, "params": params})
    if not items:
        raise ValueError("w okolicy wejścia nie ma własnych ani zaimportowanych klocków sceny do zapisania")
    # Keep an entrance accent from the source automation only if the authored lights did not cover it.
    allowed = keys_for(rig, "scene")
    authored = [_claim(i, show, rig, allowed) for i in show.items if i.layer == "reczne"
                and i.start_bar <= drop < i.end_bar and not _muted(show, i)]
    for item in show.items:
        if item.layer != "auto" or item.effect != "hit" or abs(item.start_bar - drop) > 1e-6 or _muted(show, item):
            continue
        lamps, fields = _claim(item, show, rig, allowed)
        scope = scope_at(item, drop)
        if scope is not None:
            lamps &= scope
        claimed = set().union(*(keys for keys, attrs in authored if fields & attrs))
        lamps -= claimed
        right = min(end, item.end_bar)
        if lamps and drop < right:
            block = _scene_params(item, part(item, drop, right), rig)
            if block is not None:
                effect, params = block
                items.append({"start": 0.0, "end": right - drop, "effect": effect,
                              "params": params | {"fixtures": sorted(lamps)}})
    return {"id": uuid4().hex, "name": name.strip(), "before": drop - start, "after": end - drop, "items": items}, skipped


def _claim(item: Item, show: Show, rig, allowed: set[str]) -> tuple[set[str], set[str]]:
    params, effect = item.params, item.effect
    if effect == "move":
        fixtures, fields = set(HEADS), LIGHT | {"target"}
    elif effect == "spot" or effect == "circle":
        fixtures, fields = set(params.get("heads", HEADS)), LIGHT | {"target"}
    elif effect == "palette":
        fixtures = set({"heads": HEADS, "pars": PARS}.get(params.get("target"), (*HEADS, *PARS)))
        fields = LIGHT
    elif effect == "fade":
        fixtures, fields = {k for g in params["groups"] for k in GROUPS.get(g, ())}, {"intensity"}
    elif effect in ("hit", "strobe"):
        fixtures, fields = set(params["fixtures"]), LIGHT | {"strobe_hz"}
    elif effect == "fragment":
        data = fragments.load(params.get("fragment"))
        fixtures, fields = set(data["lamps"]) if data else allowed, LIGHT | {"strobe_hz"}
    elif effect == "uv":
        fixtures, fields = {k for k in allowed if rig.fixtures[k].kind == "par_uv"}, {"uv"}
    elif effect in ("home", "laser", "fog"):
        return set(), set()
    else:
        fixtures, fields = allowed, ALL
    if only := params.get("only"):
        fields = set(only)
        if params.get("solo") or show.track.get("auto_mute"):
            fields.add("intensity")
    return fixtures & allowed, fields


def _subtract(start: float, end: float, exclusions: list[tuple]) -> list[tuple[float, float]]:
    kept, at = [], start
    for left, right in sorted(exclusions):
        if left >= end:
            break
        if right <= at:
            continue
        if at < left:
            kept.append((at, left))
        at = max(at, right)
    if at < end:
        kept.append((at, end))
    return kept


def _lane(track: dict, item: Item, default_lanes: list[dict]) -> str:
    group = {"move": "heads", "circle": "heads", "spot": "heads", "fade": "fade", "hit": "accents",
             "fragment": "agent", "palette": "par_colors" if item.params.get("target") == "pars" else "colors"}[item.effect]
    lanes = track["lanes"]
    for lane in lanes:
        if lane["group"] == group and not lane.get("mute") and (group != "agent" or lane["name"].startswith("Szablony przejść")):
            return lane["name"]
    default = next((l["name"] for l in default_lanes if l["group"] == group), "Import")
    base = "Szablony przejść" if group == "agent" else f"Szablony · {default}"
    occupied = {l["name"] for l in lanes}
    name, number = base, 1
    while name in occupied:
        number += 1
        name = f"{base} {number}"
    lanes.append({"name": name, "group": group})
    return name


def fit(template: dict, show: Show, rig, start: float, drop: float, end: float, part,
        min_bars: float, default_lanes: list[dict]) -> tuple[Show, int, int, int]:
    """Protect overlapping manual values and pinned groups, while retaining the other pieces of every cue."""
    track = show.track | {"lanes": copy.deepcopy(show.track["lanes"])}
    allowed = keys_for(rig, "scene")
    protected = [(i.start_bar, _end(i, show.grid), *_claim(i, show, rig, allowed)) for i in show.items
                 if i.layer == "reczne" and i.start_bar < end and start < _end(i, show.grid)]
    protected += [(pin["start"], pin["end"], keys_for(rig, pin["group"]), ALL)
                  for pin in track.get("director_pins", [])]
    added, skipped, missing = [], 0, 0
    for block in template["items"]:
        if block["effect"] not in EFFECTS:
            skipped += 1
            continue
        scale = (drop - start) / template["before"] if block["start"] < 0 else (end - drop) / template["after"]
        item = Item("reczne", block["effect"], round(drop + block["start"] * scale, 9),
                    round(drop + block["end"] * scale, 9), copy.deepcopy(block["params"]))
        if item.effect == "fragment":
            previous = item.params.get("time_scale", 1.0)
            rate = previous * scale if fragments.time_scale(previous) else 0.0
            if not fragments.time_scale(rate) or fragments.scene_fragment(item.params.get("fragment"), rig) is None:
                skipped += 1
                missing += 1
                continue
            # Fixture curves carry their own clock. Native movement stays on the target beat grid.
            item.params["time_scale"] = rate
        lamps, fields = _claim(item, show, rig, allowed)
        if not lamps:
            skipped += 1
            continue
        cuts = [(a, b) for a, b, lamps_there, fields_there in protected if lamps & lamps_there and fields & fields_there]
        parts = _subtract(item.start_bar, item.end_bar, cuts)
        minimum = max(min_bars, FLASH_MIN_S / show.grid.seconds_per_bar) if item.effect == "hit" else min_bars
        kept = [(a, b) for a, b in parts if b - a >= minimum - 1e-9]
        if kept != [(item.start_bar, item.end_bar)]:
            skipped += 1
        if kept:
            lane = _lane(track, item, default_lanes)
            for a, b in kept:
                params = part(item, a, b) | {"lane": lane, "transition_template": template["id"]}
                added.append(Item("reczne", item.effect, a, b, params))
    return Show(track, show.grid, [*show.items, *added]), len(added), skipped, missing
