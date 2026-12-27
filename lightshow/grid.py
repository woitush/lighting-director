"""Bars and seconds. Bar 1.0 starts at the track's first beat; 4 beats per bar."""

from __future__ import annotations

from dataclasses import dataclass

BEATS_PER_BAR = 4


@dataclass(frozen=True)
class Grid:
    bpm: float
    first_beat: float

    @property
    def seconds_per_bar(self) -> float:
        return BEATS_PER_BAR * 60.0 / self.bpm

    def seconds_at(self, bar: float) -> float:
        return self.first_beat + (bar - 1.0) * self.seconds_per_bar

    def bar_at(self, seconds: float) -> float:
        return 1.0 + (seconds - self.first_beat) / self.seconds_per_bar
