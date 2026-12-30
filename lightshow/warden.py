"""The last word on what may stay lit, whoever asked for it: the show, both decks, keys, looks, the operator.

The rules in show.py look at one block at a time; blocks, pads and decks can still add up. This looks at the light that
is about to go out, on a clock of its own (the track's may stand still, jump or run faster), and keeps:
  - smoke: at most 10 s at a time, then three times as long without (at most 30 s);
  - a laser of the automation or an agent: at most 2 bars at a time, then at least a beat dark (the owner's own is his);
  - the whole room flashing 5 times a second or more: at most 2 s, then 8 bars without; past that it melts into a
    steady light. Lamps taking turns (a chase) are no flash of the room, and the user's own strobe is theirs: it
    flashes as long as they want.
What the settings file does not allow never lights at all, here in the simulator just as on the lamps: no smoke, no laser,
and without `strobe` neither the room nor any single lamp flashes more than 3 times a second (the strobes themselves are lit without blinking where
they are made: engine, autoloops, looks, operator).
"""

from __future__ import annotations

from collections import deque
import math

from .flicker import FAST_PER_S, SWING
from .show import FOG_MAX_PAUSE_S, FOG_MAX_SECONDS, FOG_PAUSE_FACTOR, LASER_MAX_BARS, STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS

LIGHTS = ("par", "par_uv", "head", "cob")
STALL_S = 0.5              # no frame for this long: the lamps were dark meanwhile (stage_line), so everything starts anew
SLACK_S = 0.1              # a block exactly as long as allowed is allowed
MELT_S = 1.5               # how fast the steady light sinks while the show goes on flashing under it
LASER_MAX_S = 6.0          # two bars of a very slow (or wrong) tempo
CALM_PER_S = 3             # flashes a second that stay without the strobe's permission


class Warden:
    def __init__(self):
        self.at: float | None = None
        self._lit: dict[str, list] = {}            # smoke and lasers: key -> [lit since, last seen lit, shut]
        self._free: dict[str, float] = {}          # ... and from when they may light again
        self._up, self._peak, self._low = True, 0.0, 1.0
        self._flashes: deque[float] = deque(maxlen=64)
        self._run: float | None = None             # since when the room has been flashing fast
        self._rested_at = -1e9                      # from when it may do so again
        self._held: dict[str, float] = {}
        self._single: dict[str, list] = {}

    def step(self, state: dict, rig, now: float, seconds_per_bar: float) -> None:
        """`state`: the lamps' states about to be sent, changed in place."""
        if self.at is not None and not 0 <= now - self.at <= STALL_S:
            self._lit, self._run, self._held, self._single = {}, None, {}, {}
            self._flashes.clear()
        passed = 0.0 if self.at is None else max(0.0, min(STALL_S, now - self.at))
        self.at = now
        for key, fixture in rig.fixtures.items():
            if fixture.kind in ("fog", "laser") and not rig.allow["fog" if fixture.kind == "fog" else "lasers"]:
                state[key].intensity = 0.0
            elif fixture.kind == "fog":
                self._short(state[key], key, now, FOG_MAX_SECONDS, lambda lit: min(FOG_MAX_PAUSE_S, FOG_PAUSE_FACTOR * lit))
            elif fixture.kind == "laser" and state[key].own_laser:
                self._lit.pop(key, None)
                self._free.pop(key, None)
            elif fixture.kind == "laser":
                self._short(state[key], key, now, min(LASER_MAX_S, LASER_MAX_BARS * seconds_per_bar), lambda _lit: seconds_per_bar / 4)
        self._room({k: s for k, s in state.items() if rig.fixtures[k].kind in LIGHTS}, now, passed, STROBE_MIN_GAP_BARS * seconds_per_bar, rig.allow["strobe"])

    def _short(self, lamp, key: str, now: float, most: float, pause) -> None:
        run = self._lit.get(key)
        if lamp.intensity <= 0:
            if run is not None:
                if not run[2]:
                    self._free[key] = run[1] + pause(run[1] - run[0]) - SLACK_S
                del self._lit[key]
            return
        if run is None:
            shut = now < self._free.get(key, -1e9)
            run = self._lit[key] = [now, now, shut]
        if not run[2]:
            run[1] = now
            if now - run[0] > most + SLACK_S:
                run[2] = True
                self._free[key] = now + pause(now - run[0]) - SLACK_S
        if run[2]:                                   # dark until it was let go and has had its pause
            lamp.intensity = 0.0

    def _room(self, lights: dict, now: float, passed: float, gap: float, strobe: bool = True) -> None:
        if strobe and any(s.own_strobe for s in lights.values()):
            self._flashes.clear()
            self._run, self._held = None, {}
            return
        level = max(sum(s.intensity for s in lights.values()) / max(1, len(lights)), max((s.uv for s in lights.values()), default=0.0))
        if self._up:
            self._peak = max(self._peak, level)
            if level < self._peak - SWING:
                self._up, self._low = False, level
        else:
            self._low = min(self._low, level)
            if level > self._low + SWING:
                self._up, self._peak = True, level
                self._flashes.append(now)
        while self._flashes and now - self._flashes[0] > 1.0:
            self._flashes.popleft()
        fast = len(self._flashes) >= FAST_PER_S if strobe else len(self._flashes) > CALM_PER_S
        if fast and self._run is None:
            self._run = self._flashes[0]
        elif not fast and self._run is not None:
            self._run = None
            self._rested_at = max(self._rested_at, now - 1.0 + gap)       # the last fast flash was about a second ago
        steady = self._run is not None and (not strobe or now - self._run > STROBE_MAX_SECONDS + SLACK_S or self._run < self._rested_at - SLACK_S)
        sink = math.exp(-passed / MELT_S)
        hurried = set() if strobe else {key for key, lamp in lights.items() if self._quick(key, max(lamp.intensity, lamp.uv), now)}
        for key, lamp in lights.items():
            held = max(lamp.intensity, self._held.get(key, 0.0) * sink)
            self._held[key] = held
            glow = max(lamp.uv, self._held.get(key + ":uv", 0.0) * sink)
            self._held[key + ":uv"] = glow
            if steady or key in hurried:
                lamp.intensity, lamp.uv = held, glow

    def _quick(self, key: str, level: float, now: float) -> bool:
        """Whether this lamp by itself goes from dark to light more often than CALM_PER_S."""
        lamp = self._single.setdefault(key, [True, 0.0, 1.0, deque(maxlen=64)])         # lit now, brightest, darkest, its flashes
        up, peak, low, flashes = lamp
        if up:
            peak = max(peak, level)
            if level < peak - SWING:
                up, low = False, level
        else:
            low = min(low, level)
            if level > low + SWING:
                up, peak = True, level
                flashes.append(now)
        lamp[:3] = up, peak, low
        while flashes and now - flashes[0] > 1.0:
            flashes.popleft()
        return len(flashes) > CALM_PER_S
