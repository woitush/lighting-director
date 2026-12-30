"""Show file: items placed on the bar grid, in an automatic and a manual layer."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
import os
from pathlib import Path
import time

from .grid import Grid

LAYERS = ("auto", "reczne")
STROBE_MAX_SECONDS = 2.0      # ... of the automation's and an agent's strobes; the owner's own (own_strobe) last as they like
STROBE_MIN_GAP_BARS = 8.0
HOLD_SECONDS = 120.0          # recording or trying a key whose release never came (the page closed): it ends by itself
LASER_MAX_BARS = 2.0          # ... of the automation's and an agent's lasers; the owner's own (own_laser) last as he likes
BLINKS = (2, 1, 0.5, 0.25, 0.125, 0.0625)      # a laser's "blink": lit for half of every so many bars
FOG_MAX_SECONDS, FOG_MAX_PAUSE_S, FOG_PAUSE_FACTOR = 10.0, 30.0, 3.0     # like the operator's smoke button
STROBE_MAX_HZ = 12.0  # well below 40 fps / 2, so a strobe can never read as steady light


@dataclass
class Item:
    layer: str
    effect: str
    start_bar: float
    end_bar: float
    params: dict = field(default_factory=dict)


@dataclass
class Show:
    track: dict
    grid: Grid
    items: list[Item]


def load_show(path) -> Show:
    return decode_show(json.loads(Path(path).read_text(encoding="utf-8")))


def decode_show(data) -> Show:
    if isinstance(data["track"], dict) and isinstance(data["track"].get("beats"), dict):
        from .beats import Beats
        data["track"]["beats"] = Beats(data["track"]["beats"])
    return Show(track=data["track"], grid=Grid(data["bpm"], data["first_beat"]),
                items=[Item(**item) for item in data["items"]])


def patient(work, *args):
    """Do this with a file, a few times if somebody has it open just now (an agent reading, a virus scanner)."""
    for _ in range(4):
        try:
            return work(*args)
        except PermissionError:
            time.sleep(0.02)
    return work(*args)


def save_show(show: Show, path) -> None:
    data = {"track": show.track, "bpm": show.grid.bpm, "first_beat": show.grid.first_beat,
            "items": [asdict(item) for item in show.items]}
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Write to a temporary file and swap it in, so a crash never leaves half a show.
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    patient(os.replace, temp, target)


def by_agent(item: Item) -> bool:
    """A block an agent made and the owner has not touched: once they correct it, it is their ("own")."""
    return item.params.get("own") is not True and (item.params.get("by") == "agent" or item.params.get("lane") == "Agent")


def _own(item: Item) -> bool:
    return item.params.get("own") is True or item.layer == "reczne" and not by_agent(item)


def own_strobe(item: Item) -> bool:
    """A strobe of the owner's: recorded by them, or moved or stretched by their hand ("own"). No longest time, no pause."""
    return item.effect == "strobe" and _own(item)


def own_laser(item: Item) -> bool:
    """A laser of the owner's: no longest time, no pause. What it may show is still only what they approved at the lamps."""
    return item.effect == "laser" and _own(item)


def validate(show: Show, rig) -> list[str]:
    from .effects import EFFECTS
    from .mixer import GROUPS

    errors = []
    for item in show.items:
        if item.effect not in EFFECTS:
            errors.append(f"nieznany efekt „{item.effect}” w takcie {item.start_bar:g}")
        if item.layer not in LAYERS:
            errors.append(f"nieznana warstwa „{item.layer}” w takcie {item.start_bar:g}")
        if item.end_bar <= item.start_bar:
            errors.append(f"element „{item.effect}” w takcie {item.start_bar:g} kończy się przed początkiem")
        if item.effect == "strobe" and not 0 < item.params.get("hz", 8.0) <= STROBE_MAX_HZ:
            errors.append(f"strobo w takcie {item.start_bar:g}: częstotliwość {item.params.get('hz')} Hz, "
                          f"dozwolone do {STROBE_MAX_HZ:g} Hz")
        if item.effect == "strobe" and item.params.get("timing", "hz") not in ("hz", "music"):
            errors.append(f"strobo w takcie {item.start_bar:g}: do muzyki albo stałe Hz")
        if item.params.get("curve") is not None:
            from .curve import problem as wrong_curve
            wrong = wrong_curve(item.params["curve"])
            if wrong:
                errors.append(f"„{item.effect}” w takcie {item.start_bar:g}: {wrong}")
        if item.effect == "fade":
            for name in ("from", "to"):
                value = item.params.get(name)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
                    errors.append(f"jasność w takcie {item.start_bar:g}: początek i koniec od 0 do 100%")
                    break
            groups = item.params.get("groups")
            if not isinstance(groups, list) or not groups or any(g not in [*GROUPS, "home"] for g in groups):
                errors.append(f"jasność w takcie {item.start_bar:g}: wybierz głowy, PAR-y, COB albo Dom")
        if item.effect == "home":
            from .home_show import problem as wrong_home
            wrong = wrong_home(item.params)
            if wrong:
                errors.append(f"światła domowe w takcie {item.start_bar:g}: {wrong}")
        if item.effect == "fragment":
            from .fragments import load, time_scale
            at = item.params.get("from_bar", 1.0)
            scale = item.params.get("time_scale", 1.0)
            if not time_scale(scale):
                errors.append(f"fragment w takcie {item.start_bar:g}: złe tempo fragmentu")
            elif load(item.params.get("fragment"), show.grid.seconds_per_bar * scale) is None:
                errors.append(f"fragment w takcie {item.start_bar:g}: nie ma pliku „{item.params.get('fragment')}”")
            elif isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at):
                errors.append(f"fragment w takcie {item.start_bar:g}: zły początek")
        phrase = item.params["loop"].get("phrase") if item.effect == "autoloop" and isinstance(item.params.get("loop"), dict) else None
        if phrase:
            from .mystyle import problem
            wrong = problem(phrase, show.grid.seconds_per_bar)
            if wrong:
                errors.append(f"wzór w takcie {item.start_bar:g}: {wrong}")
        if item.effect == "laser" and item.params.get("laser") not in rig.fixtures:
            errors.append(f"nieznany laser „{item.params.get('laser')}” w takcie {item.start_bar:g}")
        if item.effect == "laser" and item.params.get("blink") is not None and item.params["blink"] not in BLINKS:
            errors.append(f"laser w takcie {item.start_bar:g}: tempo migania od 2 taktów do 1/16 taktu")
        if item.effect == "laser" and not own_laser(item) and item.end_bar - item.start_bar > LASER_MAX_BARS + 1e-9:
            errors.append(f"laser w takcie {item.start_bar:g} jest za długi: limit to {LASER_MAX_BARS:g} takty")
        if item.effect in ("uv", "fog"):
            name, level = {"uv": "UV", "fog": "dym"}[item.effect], item.params.get("level", 1.0)
            if isinstance(level, bool) or not isinstance(level, (int, float)) or not 0 < level <= 1:
                errors.append(f"{name} w takcie {item.start_bar:g}: siła od 1 do 100%")
        for key in item.params.get("fixtures", []) + item.params.get("heads", []):
            if key not in rig.fixtures:
                errors.append(f"nieznana lampa „{key}” w takcie {item.start_bar:g}")
            elif rig.fixtures[key].kind in ("laser", "fog"):       # their own effects have limits, this one would not
                errors.append(f"„{item.effect}” w takcie {item.start_bar:g} nie może zapalić „{key}”: laser i dym mają własne klocki")

    track = show.track if isinstance(show.track, dict) else {}
    sense = track.get("sense")
    if sense is not None and (isinstance(sense, bool) or not isinstance(sense, (int, float)) or not 0 <= sense <= 1):
        errors.append("czułość automatu: od 0 do 100%")
    if track.get("home") not in (None, "own", "follow"):
        errors.append("światła domowe: własne pomysły automatu albo za lampami sceny")
    if track.get("beats") is not None:
        from .beats import problem as wrong_beats
        if wrong_beats(track["beats"]):
            errors.append(wrong_beats(track["beats"]))

    contrast = track.get("contrast")
    if contrast is not None and (isinstance(contrast, bool) or not isinstance(contrast, (int, float)) or not 0 <= contrast <= 1):
        errors.append("kontrast automatu: od 0 do 100%")

    puffs = sorted((item for item in show.items if item.effect == "fog"), key=lambda i: i.start_bar)
    lasts = [(p.end_bar - p.start_bar) * show.grid.seconds_per_bar for p in puffs]
    for puff, seconds in zip(puffs, lasts):
        if seconds > FOG_MAX_SECONDS + 1e-6:
            errors.append(f"dym w takcie {puff.start_bar:g} trwa {seconds:.1f} s, limit {FOG_MAX_SECONDS:g} s")
    for previous, seconds, puff in zip(puffs, lasts, puffs[1:]):
        need = min(FOG_MAX_PAUSE_S, FOG_PAUSE_FACTOR * seconds)
        pause = (puff.start_bar - previous.end_bar) * show.grid.seconds_per_bar
        if pause < need - 1e-6:
            errors.append(f"dym w takcie {puff.start_bar:g} za wcześnie po poprzednim (przerwa {max(0.0, pause):.0f} s, potrzeba {need:.0f} s)")

    strobes = sorted((item for item in show.items if item.effect == "strobe" and not own_strobe(item)), key=lambda i: i.start_bar)
    for item in strobes:
        seconds = show.grid.seconds_at(item.end_bar) - show.grid.seconds_at(item.start_bar)
        if seconds > STROBE_MAX_SECONDS + 1e-9:
            errors.append(f"strobo w takcie {item.start_bar:g} trwa {seconds:.2f} s, limit {STROBE_MAX_SECONDS:g} s")
    for previous, item in zip(strobes, strobes[1:]):
        if item.start_bar - previous.end_bar < STROBE_MIN_GAP_BARS - 1e-9:
            errors.append(f"strobo w takcie {item.start_bar:g} za wcześnie po poprzednim "
                          f"(przerwa {item.start_bar - previous.end_bar:g} taktu, minimum {STROBE_MIN_GAP_BARS:g})")
    return errors


RISKY = ("strobe", "laser", "fog")


def made_safe(show: Show, rig) -> tuple[Show, list[Item]]:
    """A show from a file, without what breaks the rules of strobe, lasers and smoke: (show, what was left out).
    A file may come from an older version of the program or be written by hand; the rest of it still plays."""
    if not validate(show, rig):
        return show, []
    risky = lambda i: i.effect in RISKY or any(rig.fixtures[k].kind in ("laser", "fog") for k in i.params.get("fixtures", []) if k in rig.fixtures)
    kept, left_out = [], []
    calm = set(validate(Show(show.track, show.grid, [i for i in show.items if not risky(i)]), rig))
    for item in sorted(show.items, key=lambda i: i.start_bar):
        if risky(item) and set(validate(Show(show.track, show.grid, [k for k in kept if risky(k)] + [item]), rig)) - calm:
            left_out.append(item)
        else:
            kept.append(item)
    gone = {id(i) for i in left_out}
    show.items[:] = [i for i in show.items if id(i) not in gone]
    return show, left_out
