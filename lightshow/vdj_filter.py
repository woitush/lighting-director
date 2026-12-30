"""Translate the deck's acknowledged Color FX filter into smooth accent attenuation."""

from __future__ import annotations

import math

from .vdj_midi import Deck

FILTER_LABELS = {"filter", "filtr", "filtre", "filtro"}
KINDS = ("kick", "clap", "hat")
NEUTRAL = (1.0, 1.0, 1.0)
SMOOTH_S = 0.18
CENTER_DEAD_ZONE = 0.05  # fraction of one half of knob travel


def filter_active(deck: Deck, *, armed: bool = False) -> bool:
    """An explicit fallback can fill in missing signals. Known non-filter effects always remain neutral."""
    if deck.filter_enabled is False:
        return False
    if deck.filter_fx is not None and deck.filter_fx.casefold() not in FILTER_LABELS:
        return False
    return armed or (deck.filter_fx is not None and deck.filter_enabled is True)


def _target(deck: Deck, armed: bool) -> tuple[float, float, float]:
    if not filter_active(deck, armed=armed):
        return NEUTRAL
    position = 2 * deck.mixer.get("filter", 0.5) - 1
    extent = max(0.0, min(1.0, (abs(position) - CENTER_DEAD_ZONE) / (1.0 - CENTER_DEAD_ZONE)))
    strength = extent * extent * (3 - 2 * extent)
    # Left is low-pass (hats first). Right is high-pass (kicks first). Keep the other band's response intact.
    cut = (0.0, 0.55, 1.0) if position < 0 else (1.0, 0.35, 0.0)
    return tuple(1 - amount * strength for amount in cut)


class FilterResponse:
    """Filter changes can only damp existing automatic accents; the clock and beat selection are independent."""

    def __init__(self):
        self._last: dict[int, tuple[float, tuple[float, float, float]]] = {}

    def step(self, number: int, deck: Deck, now: float, *, armed: bool = False) -> dict[str, float]:
        previous_at, previous = self._last.get(number, (now, NEUTRAL))
        elapsed = max(0.0, now - previous_at)
        weight = -math.expm1(-elapsed / SMOOTH_S)
        target = _target(deck, armed)
        gains = tuple(_ease(a, b, weight) for a, b in zip(previous, target))
        self._last[number] = now, gains
        return dict(zip(KINDS, gains))


def _ease(value: float, target: float, weight: float) -> float:
    return target if abs(value - target) < 0.002 else value + weight * (target - value)
