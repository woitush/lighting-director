"""Operator panel layer: what someone pressed, with the limits the server enforces.

Times are seconds on the server's monotonic clock. Held controls stay on only
while the panel keeps confirming them (KEEPALIVE_TIMEOUT); switched ones (latch)
until someone lets them go. Smoke and the flash have a limit, smoke a pause after
it too. The rest last as long as they are on. In which order they work: pult.py.
"""

from __future__ import annotations

from dataclasses import dataclass

from .effects import HEADS, PARS, FixtureState, color, deal, named_target
from .palettes import PALETTES
from .pult import GROUPS, mute

KEEPALIVE_TIMEOUT = 0.6
FOG_PAUSE_FACTOR = 3.0
STROBE_HZ = 10.0
HEAD_TARGETS = ("console", "centre", "left", "right", "up")
LIGHT_KINDS = ("par", "par_uv", "head", "cob")


@dataclass
class _Hold:
    started: float
    last_seen: float
    latched: bool = False              # switched on: it does not need the page
    wired: bool = False                # a pad under a finger: it says when it is let go, and nothing in between


class Operator:
    def __init__(self, seconds_per_bar: float, lasers=(), off=()):
        # name -> (max seconds or None, pause after)
        self.limits = {
            "strobe": (None, 0.0),
            "fog": (10.0, 30.0),
            "flash": (4.0, 0.0),
            "blackout": (None, 0.0),
            "uv": (None, 0.0),
            **dict.fromkeys(lasers, (None, 0.0)),
        }
        self.lasers, self.off = tuple(lasers), frozenset(off)       # off: not allowed in the settings
        self.muted: set[str] = set()       # groups of lamps the show may not light (pult.GROUPS)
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
            end = float("inf") if hold.latched or hold.wired else hold.last_seen + KEEPALIVE_TIMEOUT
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

    def press(self, name: str, now: float, latch: bool = False, wired: bool = False) -> str | None:
        """Start a held control (latch: a switched one, wired: one held on a pad). Returns why it was refused, or None."""
        self._check(name)
        self._update(now)
        if name in self.off:
            return "wyłączone w ustawieniach"
        if name in self.holds:
            self.holds[name].last_seen = now
            self.holds[name].latched |= bool(latch)
            self.holds[name].wired |= bool(wired)
            return None
        wait = self.cooldown_until.get(name, 0.0) - now
        if wait > 0:
            return f"przerwa jeszcze {wait:.0f} s"
        self.holds[name] = _Hold(now, now, bool(latch), bool(wired))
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

    def unplug(self, now: float) -> None:
        """The pads are gone: what they held goes too."""
        for name in [n for n, hold in self.holds.items() if hold.wired and not hold.latched]:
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
        if uv:
            self.holds["uv"] = _Hold(0.0, 0.0, True)
        elif uv is not None:
            self.holds.pop("uv", None)
        if master is not None:
            self.master = max(0.0, min(1.0, float(master)))

    def reset(self) -> None:
        """'Program': back to the show as programmed (held controls end by themselves)."""
        self.palette: str | None = None
        self.holds.pop("uv", None)
        self.heads: str | None = None
        self.master = 1.0

    @property
    def uv(self) -> bool:
        return "uv" in self.holds

    def mute(self, group: str, on: bool) -> None:
        if group not in GROUPS:
            raise ValueError(f"nie ma takiej grupy lamp: {group}")
        (self.muted.add if on else self.muted.discard)(group)

    def let_go(self, now: float) -> None:
        """Everything the operator changed goes at once. Lasers put out for the evening stay out: only their own
        button brings them back."""
        self._update(now)
        for name in list(self.holds):
            self._end(name, now)
        self.reset()
        self.muted &= {"lasers"}

    def status(self, now: float) -> dict:
        active = self.active(now)
        return {
            "holds": {name: {"on": name in active, "latched": name in active and self.holds[name].latched, "max_s": self.limits[name][0],
                             "left_s": round(self.limits[name][0] - (now - self.holds[name].started), 1)
                             if name in active and self.limits[name][0] is not None else None,
                             "pause_s": max(0.0, round(self.cooldown_until.get(name, 0.0) - now, 1))}
                      for name in self.limits},
            "palette": self.palette, "uv": self.uv, "heads": self.heads, "master": self.master,
            "muted": [group for group in GROUPS if group in self.muted],
        }


def apply_operator(frame: dict[str, FixtureState], op: Operator, rig, now: float) -> dict[str, FixtureState]:
    """Lay the operator's controls over a rendered show frame (mutates and returns it)."""
    return apply_hands(apply_toggles(frame, op, rig), op, rig, now, op.muted)


def apply_toggles(frame: dict[str, FixtureState], op: Operator, rig) -> dict[str, FixtureState]:
    """Colours, aim and brightness: the show goes on under them."""
    kinds = {key: rig.fixtures[key].kind for key in frame}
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
            frame[key].uv *= op.master
        elif kind == "laser" and op.master <= 0:      # it cannot be dimmed, but "everything dark" means it too
            frame[key].intensity = 0.0
    return frame


def apply_hands(frame: dict[str, FixtureState], op: Operator, rig, now: float, muted=(), dark: bool = False,
                *, strobe_pulse: bool | None = None) -> dict[str, FixtureState]:
    """The muted groups, the dark (a blackout, or `dark`: "Cisza do dropu") and over them what the owner holds himself."""
    active = op.active(now)
    dark = dark or "blackout" in active
    kinds = {key: rig.fixtures[key].kind for key in frame}
    lit = {key for key, kind in kinds.items() if kind == "par_uv" and frame[key].intensity > 0}
    mute(frame, rig, muted)
    if dark:
        for state in frame.values():
            state.intensity, state.uv = 0.0, 0.0
    if "flash" in active:
        for key, kind in kinds.items():
            if kind in LIGHT_KINDS:
                frame[key].intensity, frame[key].color = 1.0, (1.0, 1.0, 1.0)
    if "strobe" in active:
        on = not rig.allow["strobe"] or ((now * STROBE_HZ) % 1.0 < 0.5 if strobe_pulse is None else strobe_pulse)
        for key, kind in kinds.items():
            if kind in ("par", "par_uv", "cob"):
                frame[key].intensity, frame[key].color = (1.0 if on else 0.0), (1.0, 1.0, 1.0)
                frame[key].strobe_hz, frame[key].own_strobe = 0.0, rig.allow["strobe"] and strobe_pulse is None
                if kind == "par_uv":
                    (lit.add if on else lit.discard)(key)
    if "uv" in active:
        # Under a finger, or over the operator's own dark: always. Switched on for longer: with the show's hits and fades.
        always = dark or not op.holds["uv"].latched
        for key, kind in kinds.items():
            if kind == "par_uv" and (always or key in lit):
                frame[key].uv = op.master
    for key in op.lasers:
        if key in active and key in frame and rig.allow["lasers"]:
            state = frame[key]
            state.intensity, state.color, state.look = 1.0, (1.0, 1.0, 1.0), None
            state.own_laser, state.dark_beat = True, False
    if "fog" in active and rig.fog:
        frame[rig.fog].intensity = 1.0
    return frame
