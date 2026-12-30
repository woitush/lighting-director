"""Compare offline drop estimates with VirtualDJ's End Break markers using only cached analysis."""

from __future__ import annotations

import argparse
from bisect import bisect_left
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
from statistics import median

from .analysis import ANALYSIS_DIR, sections_for
from .audio import STEP, per_bar, sections_from_bass
from .grid import BEATS_PER_BAR
from .vdj_db import _norm, load_tracks
from .vdj_library import databases

PAIR_LIMIT = 4.0              # wider diagnostic pairs, deliberately not the hit threshold
HIT_LIMIT = 1.0
SEARCH_RADIUS = 6.0
MIN_KICK = 0.26


@dataclass(frozen=True)
class Evidence:
    beat: float
    kicks: int
    bass_before: float
    bass_after: float
    rms_after: float


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _energy_valid(energy):
    if not isinstance(energy, dict) or energy.get("step") != STEP:
        return False
    low, rms = energy.get("low"), energy.get("rms")
    return isinstance(low, list) and isinstance(rms, list) and bool(low) and len(low) == len(rms) \
        and all(_number(v) and 0 <= v <= 1 for row in (low, rms) for v in row)


def _beat(bar):
    return (bar - 1) * BEATS_PER_BAR


def _kick_positions(kicks):
    return sorted(_beat(event[0]) for event in kicks
                  if isinstance(event, (list, tuple)) and len(event) == 2 and
                  _number(event[0]) and _number(event[1]) and event[1] >= MIN_KICK)


def _evidence(around, low, rms, kick_beats):
    end = bisect_left(kick_beats, around + SEARCH_RADIUS + 1e-8)
    for i in range(bisect_left(kick_beats, around - SEARCH_RADIUS), end):
        kick = kick_beats[i]
        # A kick near a grid boundary can contribute its bass to either slot.
        slot = math.floor(kick + 0.16)
        if slot < 4 or slot + 8 > len(low):
            continue
        recent = low[slot - 4:slot]
        after = low[slot:slot + 8]
        rms_after = median(rms[slot:slot + 8])
        bass_before, bass_after = median(recent), median(after)
        rms_before = median(rms[slot - 4:slot])
        if bass_after < max(0.35, bass_before * 1.6) or bass_after - bass_before < 0.20:
            continue
        if rms_after < max(0.32, rms_before * 0.80):
            continue
        if sum(v >= max(0.27, 0.62 * bass_after) for v in after) < 6:
            continue
        nearest = kick_beats[i:bisect_left(kick_beats, kick + 4.25, lo=i)]
        slots = {math.floor(at - kick + 0.45) for at in nearest}
        count = len(slots.intersection(range(4)))
        if count >= 3 and after[0] >= 0.55 * bass_after:
            yield Evidence(kick, count, bass_before, bass_after, rms_after)


def refine(baseline, energy, kicks):
    """Keep the original estimate when there is no confirmation. Picks and evidence are in beats."""
    baseline = sorted(baseline)
    if not _energy_valid(energy) or not kicks:
        return baseline, [None] * len(baseline)
    positions = _kick_positions(kicks)
    low, rms = energy["low"], energy["rms"]
    picks = []
    for index, at in enumerate(baseline):
        # Neighbours split the search range at their midpoint so two expected
        # transitions cannot both claim the same onset.
        before = (baseline[index - 1] + at) / 2 if index else -math.inf
        after = (baseline[index + 1] + at) / 2 if index + 1 < len(baseline) else math.inf
        eligible = (e for e in _evidence(at, low, rms, positions) if before <= e.beat < after)
        picks.append(min(eligible, key=lambda e: (e.beat, -e.kicks), default=None))
    return [pick.beat if pick else at for at, pick in zip(baseline, picks)], picks


def pair_errors(reference, prediction, limit=PAIR_LIMIT):
    """One-to-one sorted pairing: maximise count within limit, then minimise absolute beat error."""
    refs, preds = sorted(reference), sorted(prediction)
    # The best ordered matching is equivalent to the unrestricted solution for distance on a line.
    n, m = len(refs), len(preds)
    table = [[(0, 0.0, ()) for _ in range(m + 1)] for _ in range(n + 1)]
    for i, ref in enumerate(refs, 1):
        for j, guess in enumerate(preds, 1):
            choices = [table[i - 1][j], table[i][j - 1]]
            diff = guess - ref
            if abs(diff) <= limit + 1e-8:
                count, cost, errors = table[i - 1][j - 1]
                choices.append((count + 1, cost + abs(diff), (*errors, diff)))
            table[i][j] = max(choices, key=lambda result: (result[0], -result[1]))
    return table[n][m][2]


@dataclass
class Score:
    tracks: int = 0
    references: int = 0
    predictions: int = 0
    tight_hits: int = 0
    errors: list[float] = field(default_factory=list)

    def add(self, reference, prediction):
        hits = len(pair_errors(reference, prediction, limit=HIT_LIMIT))
        self.tracks += 1
        self.references += len(reference)
        self.predictions += len(prediction)
        self.tight_hits += hits
        self.errors.extend(pair_errors(reference, prediction))
        return hits

    def summary(self):
        paired = len(self.errors)
        return {
            "tracks": self.tracks,
            "references": self.references,
            "predictions": self.predictions,
            "hits_within_1_beat": self.tight_hits,
            "paired_within_4_beats": paired,
            "missed_reference_markers": self.references - paired,
            "extra_predictions": self.predictions - paired,
            "median_absolute_error_beats": round(median(map(abs, self.errors)), 3) if paired else None,
        }


def _record(file):
    try:
        item = json.loads(file.read_text(encoding="utf-8-sig"))
        return item if isinstance(item, dict) else {}
    except (OSError, ValueError):
        return {}


def _same_grid(stamp, track):
    if not isinstance(stamp, dict):
        return False
    return all(_number(stamp.get(key)) and math.isclose(stamp[key], value, rel_tol=0, abs_tol=0.000002)
               for key, value in (("bpm", track.grid.bpm), ("first_beat", track.grid.first_beat)))


def _cached_kicks(folder, file, track, energy_stamp):
    leaf = file.name.removesuffix(".energy.json") + ".beats.json"
    record = _record(folder / leaf)
    stamp = record.get("stamp")
    if not _same_grid(stamp, track) or any(stamp.get(key) != energy_stamp.get(key) for key in ("size", "mtime")):
        return []
    data = record.get("beats")
    kicks = data.get("kick") if isinstance(data, dict) else None
    return kicks if isinstance(kicks, list) else []


def _drop_beats(sections):
    return [_beat(section.start_bar) for section in sections or () if section.kind == "drop"]


def evaluate(folder, tracks):
    phrase, baseline, guarded = Score(), Score(), Score()
    eligible_baseline, eligible_guarded, strict = Score(), Score(), Score()
    coverage = dict(cache_files=0, unmatched_track=0, invalid_or_grid_mismatch=0, no_complete_reference=0,
                    partial_reference=0, no_usable_kicks=0, confirmed=0, changed=0, abstained=0)
    hit_delta = {"better": 0, "same": 0, "worse": 0}
    for file in sorted(folder.glob("*.energy.json")):
        coverage["cache_files"] += 1
        record = _record(file)
        path = record.get("track")
        track = tracks.get(_norm(path)) if isinstance(path, str) else None
        if track is None:
            coverage["unmatched_track"] += 1
            continue
        energy, stamp = record.get("energy"), record.get("stamp")
        if not _same_grid(stamp, track) or not _energy_valid(energy):
            coverage["invalid_or_grid_mismatch"] += 1
            continue
        reference = [_beat(track.grid.bar_at(end)) for start, end in track.breaks
                     if _number(start) and _number(end) and 0 <= start < end and
                     (not track.length_s or end <= track.length_s)]
        if not reference:
            coverage["no_complete_reference"] += 1
            continue
        if len(reference) != len(track.breaks):
            # Unknown ends cannot establish false positives; leave partially annotated tracks out of scoring.
            coverage["partial_reference"] += 1
            continue
        raw = _drop_beats(sections_from_bass(per_bar(energy, "low")))
        phrase.add(reference, _drop_beats(sections_for(track)))
        baseline.add(reference, raw)
        kicks = _cached_kicks(folder, file, track, stamp)
        if not _kick_positions(kicks):
            coverage["no_usable_kicks"] += 1
            guarded.add(reference, raw)
            continue
        fixed, picks = refine(raw, energy, kicks)
        accepted = [pick.beat for pick in picks if pick is not None]
        coverage["confirmed"] += len(accepted)
        coverage["changed"] += sum(abs(a - b) > 1e-8 for a, b in zip(raw, fixed))
        coverage["abstained"] += len(raw) - len(accepted)
        guarded.add(reference, fixed)
        old_count = eligible_baseline.add(reference, raw)
        new_count = eligible_guarded.add(reference, fixed)
        hit_delta["better" if new_count > old_count else "worse" if new_count < old_count else "same"] += 1
        strict.add(reference, accepted)
    return {
        "pairing_limit_beats": PAIR_LIMIT,
        "hit_limit_beats": HIT_LIMIT,
        "candidate_search_radius_beats": SEARCH_RADIUS,
        "reference": "VirtualDJ End Break markers, a proxy rather than independently verified drops",
        "coverage": coverage,
        "track_hit_changes_with_cached_kicks": hit_delta,
        "all_scored_tracks": {
            "phrase_snapped_markers": phrase.summary(),
            "bass_baseline": baseline.summary(),
            "candidate_or_bass_fallback": guarded.summary(),
        },
        "tracks_with_cached_kicks": {
            "bass_baseline": eligible_baseline.summary(),
            "candidate_or_bass_fallback": eligible_guarded.summary(),
            "candidate_confirmed_only": strict.summary(),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, default=ANALYSIS_DIR, help="directory with energy and kick cache files")
    parser.add_argument("--database", type=Path, action="append", help="VirtualDJ database.xml; can repeat")
    args = parser.parse_args(argv)
    tracks = {}
    for database in args.database or databases():
        for path, track in load_tracks(database).items():
            tracks.setdefault(path, track)
    print(json.dumps(evaluate(args.analysis, tracks), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
