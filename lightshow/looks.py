"""Static looks: a bank of layers laid over the show, like SoundSwitch's Static Looks.

A look sets only some things (colour, level, head position/motion, strobe, laser,
fog) and lets the rest through. Active looks stack; a later one wins where two set
the same thing. "toggle" looks stay on; "hold" looks last while the page keeps
confirming them (keepalive), smoke never longer than its limit.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from .effects import HEADS, color
from .engine import STROBE_ON_FRACTION
from .moves import check as check_move, move_direction
from .operator import FOG_PAUSE_FACTOR, KEEPALIVE_TIMEOUT
from .settings import FOGS
from .show import STROBE_MAX_HZ

BANKS = ("1", "2", "3", "4")
PADS = 32
MODES = ("toggle", "hold")
PARTS = ("color", "intensity", "move", "strobe", "laser", "fog")
FOG_MAX_S, FOG_MAX_PAUSE_S = 10.0, 30.0
BEAM_REACH_M = 6.0
FOG_LEVEL, LASER_LEVEL = 1.0, 0.35            # of a part that does not say


def _hex(value) -> None:
    color(value)                    # raises on anything that is not #rrggbb


def validate_look(look: dict, rig) -> None:
    if not isinstance(look, dict) or not isinstance(look.get("name"), str):
        raise ValueError("look bez nazwy")
    name = look["name"]
    if look.get("mode") not in MODES:
        raise ValueError(f"{name}: tryb musi być toggle albo hold")
    for part in look.get("parts", []):
        kind = part.get("set")
        if kind not in PARTS:
            raise ValueError(f"{name}: nieznana część „{kind}”")
        keys = {"color": lambda: part["colors"], "intensity": lambda: part["levels"],
                "strobe": lambda: part["fixtures"], "laser": lambda: [part["laser"]],
                "move": lambda: part.get("heads", HEADS),
                "fog": lambda: [rig.fog or "wytwornica dymu"]}[kind]()
        unknown = [k for k in keys if k not in rig.fixtures]
        if unknown:
            raise ValueError(f"{name}: nieznane lampy {unknown}")
        if kind == "color":
            for value in part["colors"].values():
                _hex(value)
        elif kind == "intensity":
            if not all(0.0 <= float(v) <= 1.0 for v in part["levels"].values()):
                raise ValueError(f"{name}: jasność poza 0–1")
        elif kind == "move":
            check_move(part)
        elif kind == "strobe":
            if not 0 < float(part.get("hz", 0)) <= STROBE_MAX_HZ:
                raise ValueError(f"{name}: strobo najwyżej {STROBE_MAX_HZ:g} Hz")
            if look["mode"] != "hold":
                raise ValueError(f"{name}: strobo tylko w trybie przytrzymaj")
            _hex(part.get("color", "#ffffff"))
        if look["mode"] != "hold" and _special(part, rig):
            raise ValueError(f"{name}: dym i laser tylko w trybie przytrzymaj")


def _special(part: dict, rig) -> bool:
    """A part that lights smoke or a laser."""
    if part["set"] == "intensity":
        return any(float(v) > 0 and rig.fixtures[k].kind in ("fog", "laser") for k, v in part["levels"].items())
    return part["set"] == "laser" and float(part.get("level", LASER_LEVEL)) > 0 or _puffs(part)


def _puffs(part: dict) -> bool:
    return part["set"] == "fog" and float(part.get("level", FOG_LEVEL)) > 0 \
        or part["set"] == "intensity" and any(float(part["levels"].get(k, 0)) > 0 for k in FOGS)


def load_bank(path, rig) -> dict:
    """The pads: the user's own file, else bank 2 as it comes with the program."""
    if Path(path).is_file():
        banks = json.loads(Path(path).read_text(encoding="utf-8"))["banks"]
    else:
        from .looks_bank2 import bank2
        banks = {"2": bank2()}
    out = {}
    for bank in BANKS:
        slots = list(banks.get(bank) or [])[:PADS]
        slots += [None] * (PADS - len(slots))
        for look in slots:
            if look is not None:
                validate_look(look, rig)
        out[bank] = slots
    return out


def _limit_kind(look: dict) -> str | None:
    return "fog" if any(_puffs(p) for p in look.get("parts", [])) else None


@dataclass
class _Active:
    order: int
    hidden: bool = False
    started: float = 0.0
    last_seen: float | None = None          # set for hold looks


class Deck:
    def __init__(self, bank: dict, seconds_per_bar: float):
        self.bank = bank
        self.active: dict[tuple[str, int], _Active] = {}
        self.pause_until: dict[str, float] = {}
        self._order = 0

    # ---- choosing ----
    def look(self, bank: str, slot: int) -> dict:
        if bank not in self.bank or not isinstance(slot, int) or not 0 <= slot < PADS:
            raise ValueError("nie ma takiego padu")
        look = self.bank[bank][slot]
        if look is None:
            raise ValueError("pusty pad")
        if look.get("disabled"):
            raise ValueError(f"{look['name']}: {look['disabled']}")
        return look

    def _add(self, key, now, hold: bool) -> None:
        self._order += 1
        self.active[key] = _Active(self._order, started=now, last_seen=now if hold else None)

    def toggle(self, bank: str, slot: int, now: float) -> None:
        look = self.look(bank, slot)
        if look["mode"] != "toggle":
            raise ValueError(f"{look['name']}: ten pad trzeba przytrzymać")
        key = (bank, slot)
        if key in self.active:
            del self.active[key]
        else:
            self._add(key, now, hold=False)

    def press(self, bank: str, slot: int, now: float) -> bool:
        look = self.look(bank, slot)
        if look["mode"] != "hold":
            raise ValueError(f"{look['name']}: ten pad się przełącza, nie trzyma")
        self._update(now)
        kind = _limit_kind(look)
        if kind and now < self.pause_until.get(kind, 0.0):
            return False
        if (bank, slot) not in self.active:
            self._add((bank, slot), now, hold=True)
        return True

    def keepalive(self, bank: str, slot: int, now: float) -> None:
        self._update(now)                             # one that comes too late brings nothing back
        entry = self.active.get((bank, slot))
        if entry and entry.last_seen is not None:
            entry.last_seen = now

    def release(self, bank: str, slot: int, now: float) -> None:
        if (bank, slot) in self.active and self.active[(bank, slot)].last_seen is not None:
            self._end((bank, slot), now)

    def hide(self, bank: str, slot: int, hidden: bool) -> None:
        entry = self.active.get((bank, slot))
        if entry:
            entry.hidden = bool(hidden)

    def clear(self) -> None:
        self.active.clear()

    # ---- limits ----
    def _max_s(self, look) -> float | None:
        return FOG_MAX_S if _limit_kind(look) == "fog" else None

    def _end(self, key, at: float) -> None:
        entry = self.active.pop(key)
        kind = _limit_kind(self.bank[key[0]][key[1]])
        if kind == "fog":
            self.pause_until["fog"] = at + min(FOG_MAX_PAUSE_S, FOG_PAUSE_FACTOR * (at - entry.started))

    def _update(self, now: float) -> None:
        for key, entry in list(self.active.items()):
            if entry.last_seen is None:
                continue
            end = entry.last_seen + KEEPALIVE_TIMEOUT
            max_s = self._max_s(self.bank[key[0]][key[1]])
            if max_s is not None:
                end = min(end, entry.started + max_s)
            if now >= end:
                self._end(key, end)

    # ---- drawing ----
    def apply(self, frame: dict, rig, bar: float, seconds: float, now: float, strobe_rate: float = 1.0) -> None:
        self._update(now)
        beats = (bar - 1.0) * 4
        for (bank, slot), entry in sorted(self.active.items(), key=lambda item: item[1].order):
            if entry.hidden:
                continue
            for part in self.bank[bank][slot].get("parts", []):
                _apply_part(part, frame, rig, beats, seconds, strobe_rate)

    def status(self, now: float) -> dict:
        self._update(now)
        active = []
        for (bank, slot), entry in sorted(self.active.items(), key=lambda item: item[1].order):
            look = self.bank[bank][slot]
            max_s = self._max_s(look) if entry.last_seen is not None else None
            active.append({"bank": bank, "slot": slot, "name": look["name"], "hidden": entry.hidden,
                           "left_s": round(max(0.0, entry.started + max_s - now), 1) if max_s else None})
        pause = {kind: round(until - now, 1) for kind, until in self.pause_until.items() if until > now}
        return {"active": active, "pause": pause}


def _apply_part(part: dict, frame: dict, rig, beats: float, seconds: float, strobe_rate: float = 1.0) -> None:
    kind = part["set"]
    if kind == "color":
        for key, value in part["colors"].items():
            frame[key].color = color(value)
    elif kind == "intensity":
        for key, value in part["levels"].items():
            frame[key].intensity = float(value)
    elif kind == "move":
        for head in part.get("heads", HEADS):
            pos = rig.fixtures[head].pos
            d = move_direction(rig, head, part, beats)
            frame[head].target = tuple(p + BEAM_REACH_M * c for p, c in zip(pos, d))
    elif kind == "strobe":
        from .mixer import strobe_hz
        hz = strobe_hz(float(part["hz"]), strobe_rate)
        flash = rig.allow["strobe"]                      # not allowed in the settings: lit, without a blink
        lit = not flash or (seconds * hz) % 1.0 < STROBE_ON_FRACTION
        for key in part["fixtures"]:
            state = frame[key]
            state.color = color(part.get("color", "#ffffff"))
            state.intensity = float(part.get("level", 1.0)) if lit else 0.0
            state.strobe_hz, state.own_strobe = hz if flash else 0.0, flash
    elif kind == "laser":
        state = frame[part["laser"]]
        state.intensity = float(part.get("level", LASER_LEVEL))
        state.color = color(part.get("color", "#ffffff"))
    elif kind == "fog":
        frame[rig.fog].intensity = float(part.get("level", FOG_LEVEL))
