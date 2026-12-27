"""Operator panel layer: what someone pressed, with the limits the server enforces.

Times are seconds on the server's monotonic clock. Held controls stay on only
while the panel keeps confirming them (KEEPALIVE_TIMEOUT), and never longer than
their limit; then a pause follows before they can be pressed again. The strobe and
the blackout have neither: they last as long as they are held.
"""

from __future__ import annotations

from dataclasses import dataclass

from .effects import HEADS, PARS, FixtureState, color, deal, named_target
from .palettes import PALETTES

KEEPALIVE_TIMEOUT = 0.6
FOG_PAUSE_FACTOR = 3.0
STROBE_HZ = 10.0
HEAD_TARGETS = ("console", "centre", "left", "right", "up")
LIGHT_KINDS = ("par", "par_uv", "head", "cob")


@dataclass
class _Hold:
    started: float
    last_seen: float
    ended: float | None = None


class Operator:
    def __init__(self, seconds_per_bar: float):
        # name -> (max seconds or None, pause after)
        self.limits = {
            "strobe": (None, 0.0),
            "fog": (10.0, 30.0),
            "flash": (4.0, 0.0),
            "blackout": (None, 0.0),
        }
        self.holds: dict[str, _Hold] = {}
        self.cooldown_until: dict[str, float] = {}
        self.reset()

    # ---- held controls ----
    def _check(self, name: str) -> None:
        if name not in self.limits:
            raise ValueError(f"nieznany przycisk „{name}”")

    def _update(self, now: float) -> None:
        for name, hold in list(self.holds.items()):
            max_s, pause = self.limits[name]
            end = hold.last_seen + KEEPALIVE_TIMEOUT
            if max_s is not None:
                end = min(end, hold.started + max_s)
            if now >= end:
                self._end(name, end)

    def _end(self, name: str, at: float) -> None:
        hold = self.holds.pop(name, None)
        pause = self.limits[name][1]
        if name == "fog" and hold is not None:
            # A short puff earns a short pause: 3 × how long it ran, at most the full pause.
            pause = min(pause, FOG_PAUSE_FACTOR * (at - hold.started))
        self.cooldown_until[name] = at + pause

    def press(self, name: str, now: float) -> str | None:
        """Start a held control. Returns why it was refused, or None."""
        self._check(name)
        self._update(now)
        if name in self.holds:
            self.holds[name].last_seen = now
            return None
        wait = self.cooldown_until.get(name, 0.0) - now
        if wait > 0:
            return f"przerwa jeszcze {wait:.0f} s"
        self.holds[name] = _Hold(now, now)
        return None

    def keepalive(self, name: str, now: float) -> None:
        self._check(name)
        self._update(now)
        if name in self.holds:
            self.holds[name].last_seen = now

    def release(self, name: str, now: float) -> None:
        self._check(name)
        self._update(now)
        if name in self.holds:
            self._end(name, now)

    def active(self, now: float) -> set[str]:
        self._update(now)
        return set(self.holds)

    # ---- toggles ----
    def set(self, *, palette: str | None = ..., uv: bool | None = None,
            heads: str | None = ..., master: float | None = None) -> None:
        if palette is not ...:
            if palette is not None and palette not in PALETTES:
                raise ValueError(f"nieznana paleta „{palette}”")
            self.palette = palette
        if heads is not ...:
            if heads is not None and heads not in HEAD_TARGETS:
                raise ValueError(f"nieznany cel „{heads}”")
            self.heads = heads
        if uv is not None:
            self.uv = bool(uv)
        if master is not None:
            self.master = max(0.0, min(1.0, float(master)))

    def reset(self) -> None:
        """'Program': back to the show as programmed (held controls end by themselves)."""
        self.palette: str | None = None
        self.uv = False
        self.heads: str | None = None
        self.master = 1.0

    def status(self, now: float) -> dict:
        active = self.active(now)
        return {
            "holds": {name: {"on": name in active, "max_s": self.limits[name][0],
                             "left_s": round(self.limits[name][0] - (now - self.holds[name].started), 1)
                             if name in active and self.limits[name][0] is not None else None,
                             "pause_s": max(0.0, round(self.cooldown_until.get(name, 0.0) - now, 1))}
                      for name in self.limits},
            "palette": self.palette, "uv": self.uv, "heads": self.heads, "master": self.master,
        }


def apply_operator(frame: dict[str, FixtureState], op: Operator, rig, now: float) -> dict[str, FixtureState]:
    """Lay the operator's controls over a rendered show frame (mutates and returns it)."""
    active = op.active(now)
    kinds = {key: fixture.kind for key, fixture in rig.fixtures.items()}
    # A programmed blackout (every light dark) stays dark: panel toggles must not break it.
    show_dark = all(frame[key].intensity == 0 for key, kind in kinds.items() if kind in LIGHT_KINDS)

    if op.palette:
        palette = PALETTES[op.palette]
        for key, value in deal(PARS, palette["par_colors"]):
            frame[key].color = color(value)
        for key, value in deal(HEADS, palette["head_colors"]):
            frame[key].color = color(value)
    if op.heads and not show_dark:
        for key in HEADS:
            frame[key].target = named_target(rig, op.heads, key)
            frame[key].intensity = max(frame[key].intensity, 0.7)
    for key, kind in kinds.items():
        if kind in LIGHT_KINDS:
            frame[key].intensity *= op.master
    if "flash" in active:
        for key, kind in kinds.items():
            if kind in LIGHT_KINDS:
                frame[key].intensity, frame[key].color = 1.0, (1.0, 1.0, 1.0)
    if "strobe" in active:
        on = not rig.allow["strobe"] or (now * STROBE_HZ) % 1.0 < 0.5
        for key, kind in kinds.items():
            if kind in ("par", "par_uv", "cob"):
                frame[key].intensity, frame[key].color = (1.0 if on else 0.0), (1.0, 1.0, 1.0)
                frame[key].strobe_hz, frame[key].own_strobe = 0.0, rig.allow["strobe"]
    if "blackout" in active:
        for key, kind in kinds.items():
            if kind != "fog":
                frame[key].intensity, frame[key].uv = 0.0, 0.0
    # UV last: it glows only where the lamp is lit, so it follows the show's
    # hits and fades, the master, the strobe and every blackout.
    for key, kind in kinds.items():
        if kind == "par_uv":
            frame[key].uv = op.master if op.uv and frame[key].intensity > 0 else 0.0
    if "fog" in active and rig.fog:
        frame[rig.fog].intensity = 1.0
    return frame
