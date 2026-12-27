"""The preview as a mirror of the real room: how much smoke hangs in the room, by what the smoke machine was sent."""

from __future__ import annotations

FILL_S = 3.0           # full smoke for this long fills about two thirds of a small room (40 m3): by eye, not measured
CLEAR_S = 300.0        # ... and with the window shut it thins to about a third in this long: by eye, not measured


class Smoke:
    def __init__(self):
        self.level, self._at = 0.0, None

    def step(self, power: float, now: float) -> float:
        """power: what the machine gets now (0-1). The level: 0 clear air, 1 a room full of smoke."""
        from math import exp
        passed = 0.0 if self._at is None else max(0.0, now - self._at)
        self._at = now
        if power > 0:
            self.level += (1.0 - self.level) * (1.0 - exp(-power * min(passed, 1.0) / FILL_S))
        else:
            self.level *= exp(-passed / CLEAR_S)
        return self.level
