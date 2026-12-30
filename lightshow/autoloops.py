"""Autoloops: looping light programs in time with the music, like SoundSwitch's Autoloops.

An autoloop is LOOP_BARS long and built from blocks: a palette (optionally a second
one in bars 5–8), a pattern for the pars, a head move, the COBs and an optional
short strobe on the last beat of every PHRASE_BARS. `render_autoloop` is a pure
function of the bar; `Player` picks which autoloop plays and changes it every phrase.
"""

from __future__ import annotations

import json
import math
import random

from .effects import COBS, HEADS, PARS, FixtureState, color, deal
from .engine import STROBE_ON_FRACTION
from .moves import check as check_move, move_direction
from .palettes import PALETTES
from .settings import DATA

LOOP_BARS = 8
PHRASE_BARS = 16
PATTERNS = ("static", "pulse", "pulse13", "chase", "pingpong", "alternate", "sparkle", "breathe")
COB_MODES = ("off", "hit1", "build")
STROBE_MODES = ("off", "end16")
STROBE_HZ = 10.0
LOW = 0.12                      # share of the level a "dark" par keeps, so the room never goes black
BANKS = ("dynamic", "upbeat", "smooth", "random")
BEAM_REACH_M = 6.0


def par_order(rig) -> list[str]:
    """Pars from left to right (then front to back)."""
    return sorted(PARS, key=lambda k: (rig.fixtures[k].pos[0], rig.fixtures[k].pos[1]))


def validate_autoloop(loop: dict, rig) -> None:
    name = loop.get("name", "?")
    for key in ("palette", "palette_b"):
        if key in loop and loop[key] is not None and loop[key] not in PALETTES:
            raise ValueError(f"{name}: nieznana paleta „{loop[key]}”")
    if loop.get("palette") is None:
        raise ValueError(f"{name}: brak palety")
    if loop.get("pars") not in PATTERNS:
        raise ValueError(f"{name}: nieznany wzór par „{loop.get('pars')}”")
    if loop.get("cob", "off") not in COB_MODES:
        raise ValueError(f"{name}: nieznany tryb COB „{loop.get('cob')}”")
    if loop.get("strobe", "off") not in STROBE_MODES:
        raise ValueError(f"{name}: nieznany tryb strobo „{loop.get('strobe')}”")
    for key in ("pars_level", "heads_level"):
        if not 0.0 <= float(loop.get(key, 0.8)) <= 1.0:
            raise ValueError(f"{name}: {key} poza 0–1")
    check_move(loop.get("heads") or {})


def load_bank(rig) -> dict:
    """The autoloops: the user's own file `autoloops.json` in the data folder, else the 32 that come with the program."""
    from .autoloops_bank import autoloop_bank
    path = DATA / "autoloops.json"
    bank = json.loads(path.read_text(encoding="utf-8"))["banks"] if path.is_file() else autoloop_bank()
    for loops in bank.values():
        for loop in loops:
            if loop:
                validate_autoloop(loop, rig)
    return bank


def _decay(fraction: float) -> float:
    return LOW + (1 - LOW) * math.exp(-3.5 * fraction)


def _par_levels(pattern: str, order: list[str], beats: float) -> dict[str, float]:
    n, beat, frac = max(1, len(order)), math.floor(beats), beats % 1.0
    if pattern == "static":
        return {k: 1.0 for k in order}
    if pattern == "pulse":
        return {k: _decay(frac) for k in order}
    if pattern == "pulse13":
        on = int(beats % 4) in (0, 2)
        return {k: _decay(frac) if on else LOW for k in order}
    if pattern == "chase":
        return {k: 1.0 if i == beat % n else LOW for i, k in enumerate(order)}
    if pattern == "pingpong":
        p = beat % max(1, 2 * n - 2)
        lit = p if p < n else 2 * n - 2 - p
        return {k: 1.0 if i == lit else LOW for i, k in enumerate(order)}
    if pattern == "alternate":
        return {k: 1.0 if i % 2 == beat % 2 else LOW for i, k in enumerate(order)}
    if pattern == "sparkle":
        step = math.floor(beats * 4)
        return {k: 1.0 if random.Random(step * 31 + i).random() < 0.35 else LOW for i, k in enumerate(order)}
    if pattern == "breathe":
        return {k: 0.3 + 0.7 * (0.5 - 0.5 * math.cos(2 * math.pi * beats / 8)) for k in order}
    raise ValueError(f"nieznany wzór „{pattern}”")


class Player:
    """Which autoloop plays; moves on at every PHRASE_BARS boundary unless repeat is on."""

    def __init__(self, bank: dict, seed: int | None = None):
        self.bank = bank
        self.on, self.choice, self.phrase = False, (BANKS[0], 0), None
        self.repeat, self.mode, self.scope = False, "sequential", "bank"
        self.rng = random.Random(seed)

    def _slots(self) -> list[tuple[str, int]]:
        banks = BANKS if self.scope == "all" else (self.choice[0],)
        return [(b, i) for b in banks for i, loop in enumerate(self.bank.get(b) or []) if loop]

    def loop(self, bank: str, index: int) -> dict:
        if bank not in BANKS or not isinstance(index, int) or not 0 <= index < len(self.bank.get(bank) or []):
            raise ValueError("nie ma takiego autoloopu")
        loop = self.bank[bank][index]
        if not loop:
            raise ValueError("pusty autoloop")
        return loop

    def play(self, bank: str, index: int) -> None:
        self.loop(bank, index)
        self.on, self.choice, self.phrase = True, (bank, index), None

    def stop(self) -> None:
        self.on = False

    def set_repeat(self, on: bool) -> None:
        self.repeat = bool(on)

    def set_mode(self, mode: str) -> None:
        if mode not in ("sequential", "random"):
            raise ValueError("tryb: po kolei albo losowo")
        self.mode = mode

    def set_scope(self, scope: str) -> None:
        if scope not in ("bank", "all"):
            raise ValueError("zakres: ten bank albo wszystkie")
        self.scope = scope

    def _step(self, direction: int) -> None:
        slots = self._slots()
        if not slots:
            return
        if self.mode == "random" and direction > 0 and len(slots) > 1:
            self.choice = self.rng.choice([s for s in slots if s != self.choice])
            return
        position = slots.index(self.choice) if self.choice in slots else -1
        self.choice = slots[(position + direction) % len(slots)]

    def next(self) -> None:
        self._step(+1)

    def prev(self) -> None:
        self._step(-1)

    def current(self, bar: float) -> tuple[str, int] | None:
        if not self.on or not self._slots():          # an empty bank plays nothing; it never stops the lights
            return None
        phrase = math.floor((bar - 1.0) / PHRASE_BARS)
        if self.phrase is not None and phrase != self.phrase and not self.repeat:
            self._step(+1)
        self.phrase = phrase
        if self.choice not in self._slots():
            self._step(+1)
        return self.choice

    def status(self, bar: float) -> dict:
        current = self.current(bar)
        bank, index = self.choice
        loops = self.bank.get(bank) or []
        loop = loops[index] if index < len(loops) else None
        return {"on": current is not None, "bank": bank, "index": index,
                "name": loop["name"] if loop else None,
                "repeat": self.repeat, "mode": self.mode, "scope": self.scope,
                "bars_left": round(PHRASE_BARS - ((bar - 1.0) % PHRASE_BARS), 2)}


def render_autoloop(loop: dict, rig, bar: float, seconds: float, motion_bar: float | None = None,
                    motion_size: float = 1.0, strobe_rate: float = 1.0) -> dict[str, FixtureState]:
    frame = {key: FixtureState() for key in rig.fixtures}
    beats = (bar - 1.0) * 4
    bar_number = math.floor(bar)
    palette_name = loop["palette"]
    if loop.get("palette_b") and ((bar_number - 1) // 4) % 2 == 1:
        palette_name = loop["palette_b"]
    palette = PALETTES[palette_name]

    level = float(loop.get("pars_level", 0.8))
    levels = _par_levels(loop["pars"], par_order(rig), beats)
    for key, value in deal(PARS, palette["par_colors"]):
        frame[key].color = color(value)
        frame[key].intensity = level * levels[key]

    head_level = float(loop.get("heads_level", 0.7))
    head_spec = loop["heads"] if motion_size == 1.0 else loop["heads"] | {"amp": motion_size}
    head_beats = beats if motion_bar is None else (motion_bar - 1.0) * 4
    for head, value in deal(HEADS, palette["head_colors"]):
        d = move_direction(rig, head, head_spec, head_beats)
        frame[head].target = tuple(p + BEAM_REACH_M * c for p, c in zip(rig.fixtures[head].pos, d))
        frame[head].color = color(value)
        frame[head].intensity = head_level

    beat_in_bar = beats % 4
    cob = loop.get("cob", "off")
    cob_level = 0.0
    if cob == "hit1" and beat_in_bar < 1:
        cob_level = math.exp(-5 * beat_in_bar)
    elif cob == "build" and (bar_number - 1) % LOOP_BARS == LOOP_BARS - 1:
        cob_level = math.exp(-5 * ((beats * 2) % 1.0))
    for key in COBS:
        frame[key].intensity = cob_level

    if rig.allow["strobe"] and loop.get("strobe") == "end16" and bar_number % PHRASE_BARS == 0 and beat_in_bar >= 3:
        from .mixer import strobe_hz
        hz = strobe_hz(STROBE_HZ, strobe_rate)
        lit = (seconds * hz) % 1.0 < STROBE_ON_FRACTION
        for key in (*PARS, *COBS):
            frame[key].color = (1.0, 1.0, 1.0)
            frame[key].intensity = 1.0 if lit else 0.0
            frame[key].strobe_hz = hz
    return frame
