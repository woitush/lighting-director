"""Which minute of a film is which minute of their file: the bass of both laid over each other.

The browser listens to the film (tools/film/film.js) and gives the bass per second; the file's bass is already known
(audio.py). A film may start in the middle of the track, play it faster or slower, or be a whole set with the track
somewhere inside.
"""

from __future__ import annotations

import json
from pathlib import Path

from .grid import Grid

TEMPOS = (0.88, 1.14)        # how much faster or slower a DJ may play it
SHORTEST_S = 45              # seconds of film needed
SURE, APART = 0.8, 0.2       # the fit (0-1) of a certain match, and how far the next best place must be behind it
SAME_PLACE_S = 6             # places closer than this are one


def read_film(file) -> dict:
    """What film.heard() gave, saved as it came: {"step", "from", "bass": "12 40 …"}."""
    try:
        data = json.loads(Path(file).read_text(encoding="utf-8-sig"))
        bass = data["bass"]
        return {"step": float(data["step"]), "from": float(data.get("from", 0)),
                "bass": [float(v) for v in (bass.split() if isinstance(bass, str) else bass)]}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise ValueError(f"to nie jest odsłuch filmu z film.heard(): {error}") from None


def match(energy: dict, grid: Grid, film: dict) -> dict:
    """{"start", "tempo", "fit", "next_best", "sure"}: file time = start + tempo * film time."""
    import numpy as np
    step = film["step"]
    seen = np.asarray(film["bass"], float)
    if seen.size * step < SHORTEST_S or seen.std() < 1e-6:
        raise ValueError(f"za mało dźwięku do dopasowania: potrzeba co najmniej {SHORTEST_S} s filmu, w których bas się zmienia")
    low, per = np.asarray(energy["low"], float), energy["step"] * grid.seconds_per_bar
    total = np.concatenate([[0], np.cumsum(low)]) * per               # the bass up to a moment: means of any stretch
    edges = grid.first_beat + np.arange(low.size + 1) * per
    length, found = edges[-1], []

    def places(tempo: float):
        """The fit at every shift of a whole `step`, the file resampled to the film's seconds."""
        wide = step * tempo
        cuts = np.arange(0, length + wide, wide)
        mine = np.diff(np.interp(cuts, edges, total)) / wide
        need = int(max(SHORTEST_S / step, 0.6 * min(mine.size, seen.size)))
        if min(mine.size, seen.size) < need:
            return []
        n = 1 << int(np.ceil(np.log2(mine.size + seen.size)))

        def cross(a, b):
            """sum a[i + shift] * b[i] for shift = -(len b - 1) … len a - 1"""
            out = np.fft.irfft(np.fft.rfft(a, n) * np.conj(np.fft.rfft(b, n)), n)
            return np.concatenate([out[n - seen.size + 1:], out[:mine.size]])
        ones_a, ones_b = np.ones(mine.size), np.ones(seen.size)
        count = np.maximum(np.round(cross(ones_a, ones_b)), 1)
        sa, sb = cross(mine, ones_b), cross(ones_a, seen)
        va, vb = cross(mine ** 2, ones_b) - sa ** 2 / count, cross(ones_a, seen ** 2) - sb ** 2 / count
        both = cross(mine, seen) - sa * sb / count
        fit = np.where((count >= need) & (va > 1e-6) & (vb > 1e-6), both / np.sqrt(np.maximum(va * vb, 1e-12)), -1)
        shifts = np.arange(-(seen.size - 1), mine.size)
        best = np.argsort(fit)[::-1][:12]
        return [(float(fit[k]), float(shifts[k] * wide), tempo) for k in best]

    for tempo in np.arange(TEMPOS[0], TEMPOS[1], 0.0025):
        found += places(float(tempo))
    found.sort(reverse=True)
    if not found or found[0][0] <= 0:
        raise ValueError("film i plik nie mają wspólnego kawałka, który dałoby się porównać")
    fit, start, tempo = found[0]
    middle = seen.size * step / 2

    def score(start: float, tempo: float) -> float:
        cuts = start + np.arange(seen.size + 1) * step * tempo
        inside = (cuts[:-1] >= edges[0]) & (cuts[1:] <= length)
        if inside.sum() * step < SHORTEST_S:
            return -1.0
        mine = np.diff(np.interp(cuts, edges, total))[inside]
        return float(np.corrcoef(mine, seen[inside])[0, 1]) if mine.std() > 1e-9 else -1.0
    fine = max(((score(start + ds - dt * middle, tempo + dt), start + ds - dt * middle, tempo + dt)
                for ds in np.arange(-1.2, 1.25, 0.1) * step for dt in np.arange(-0.003, 0.0031, 0.0005)))
    if fine[0] > 0:
        fit, start, tempo = fine
    centre = start + tempo * middle
    other = max((f for f, s, t in found if abs(s + t * middle - centre) > SAME_PLACE_S), default=0.0)
    start -= tempo * film["from"]
    return {"start": round(float(start), 2), "tempo": round(float(tempo), 4), "fit": round(fit, 2), "next_best": round(other, 2),
            "sure": bool(fit >= SURE and fit - other >= APART)}
