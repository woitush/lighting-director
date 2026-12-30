"""Two shows at once while you mix: the light of the one that does not lead, poured into the one that does.

Which deck leads and how much of the other is seen comes from vdj_follow.Follower. The leading show keeps its heads'
targets and colours (a colour wheel cannot mix), strobes, flashes, lasers and fog. The other one gives colour and
brightness only, with its flashes smoothed out, so two shows never flash against each other.
"""

from __future__ import annotations

import math

from .effects import FixtureState

LIGHTS = ("par", "par_uv", "head", "cob")
RHYTHM_LIGHTS = ("par", "par_uv", "cob")
SMOOTH_S = 0.25              # flashes and strobes of the show that does not lead melt into a steady light
DARK_S = 1.0                 # a head dark for this long in the leading show takes the other one's colour


class Pour:
    """Keeps the smoothed light of the show that does not lead."""

    def __init__(self):
        self.key, self.at, self.soft, self.soft_home = None, None, {}, {}
        self.lit: dict[str, float] = {}               # head -> when the leading show last lit it
        self.rhythm: dict[str, tuple[float, ...]] = {}

    def forget(self) -> None:
        self.key = None

    def soften(self, key, frame: dict[str, FixtureState], now: float, home: dict | None = None,
               *, rhythm_frame: dict[str, FixtureState] | None = None) -> None:
        """Soften the other show, with an optional second frame including its analysed beat accents."""
        light = {key: _light(state) for key, state in frame.items()}
        self.rhythm = {}
        if rhythm_frame is not None:
            for key, state in rhythm_frame.items():
                original = frame.get(key)
                if original is not None and not (state.strobe_hz or original.strobe_hz) and state != original:
                    self.rhythm[key] = tuple(a - b for a, b in zip(_light(state)[:4], light[key][:4]))
        home = home or {}
        if key != self.key or self.at is None:
            self.key, self.at, self.soft, self.soft_home, self.lit = key, now, light, dict(home), {}
            return
        part = 1 - math.exp(-max(0.0, now - self.at) / SMOOTH_S)
        self.at = now
        self.soft = {k: _toward(self.soft.get(k, v), v, part) for k, v in light.items()}
        self.soft_home = {k: _toward(self.soft_home.get(k, v), v, part) for k, v in home.items()}

    def into(self, lead: dict[str, FixtureState], other: dict[str, FixtureState], share: float, rig, now: float) -> None:
        """The other show's softened light into the leading frame (in place): `share` of it, 1 - share of the lead."""
        for key, state in lead.items():
            kind = rig.fixtures[key].kind
            if kind not in LIGHTS or key not in self.soft:
                continue
            if state.intensity > 0:
                self.lit[key] = now
            soft = self.soft[key]
            if kind in RHYTHM_LIGHTS and not state.strobe_hz and key in self.rhythm:
                # The measured accent keeps its timing on top of the smoothed colour and brightness.
                level, *rgb = (a + b for a, b in zip(soft, self.rhythm[key]))
                level = max(0.0, min(1.0, level))
                soft = (level, *(max(0.0, min(level, component)) for component in rgb), soft[4])
            _mix(state, other[key], soft, share, kind == "head",
                 now - self.lit.get(key, -1e9) > DARK_S)


def pour_once(lead: dict[str, FixtureState], other: dict[str, FixtureState], share: float, rig) -> None:
    """The same without a memory: a look ahead for the slow strips."""
    for key, state in lead.items():
        if rig.fixtures[key].kind in LIGHTS:
            o = other[key]
            _mix(state, o, _light(o), share,
                 rig.fixtures[key].kind == "head", state.intensity <= 0)


def _light(state: FixtureState) -> tuple:
    return state.intensity, *(state.intensity * component for component in state.color), state.uv


def _mix(state: FixtureState, other: FixtureState, soft: tuple, share: float, head: bool, dark: bool) -> None:
    level = (1 - share) * state.intensity + share * soft[0]
    if head:
        if dark:
            state.color = other.color
        if state.target is None:
            state.target = other.target
    elif level > 0:
        state.color = tuple(min(1.0, ((1 - share) * state.intensity * c + share * s) / level)
                            for c, s in zip(state.color, soft[1:4]))
    state.intensity = level
    state.uv = (1 - share) * state.uv + share * soft[4]


def pour_home(lead: dict, other: dict, share: float, follow: dict) -> dict:
    """The home lamps' own parts of both shows; a lamp without one in a show follows the stage there (`follow`)."""
    out = {}
    for key in {**lead, **other}:
        a, b = lead.get(key) or follow.get(key), other.get(key) or follow.get(key)
        if a is None or b is None:
            a = b = a or b
        if a is not None:
            out[key] = _toward(a, b, share)
    return out


def _toward(a: tuple, b: tuple, part: float) -> tuple:
    return tuple(x + (y - x) * part for x, y in zip(a, b))
