"""Attenuate analysed impacts to reflect the deck's current audible mix."""

import math

from .vdj_midi import frequency_controls_known, frequency_gains, stem_availability


NEUTRAL = {"kick": 1.0, "clap": 1.0, "hat": 1.0}


def accent_targets(deck):
    """Return the legacy sensitivity and per-cue gains for a deck."""
    stems = stem_availability(deck)
    if not frequency_controls_known(deck) and not (stems.keys() - {"kick"}):
        # Older mappers changed the global sensitivity from these readings.
        knobs = getattr(deck, "mixer", {})
        low = min(1.0, 2 * knobs.get("eq_low", .5), 2 * knobs.get("freq_low", .5))
        return min(low, stems.get("kick", 1.0)), NEUTRAL
    eq = frequency_gains(deck)
    rhythm = stems.get("rhythm", 1.0)
    kick = stems.get("kick", rhythm)
    upper = stems.get("hihat", rhythm)
    return 1.0, {
        "kick": eq["low"] * kick,
        "clap": math.sqrt(eq["mid"] * eq["high"]) * upper,
        "hat": eq["high"] * upper,
    }
