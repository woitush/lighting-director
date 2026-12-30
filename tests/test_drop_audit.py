import json

import pytest

from lightshow.drop_audit import Score, evaluate, pair_errors, refine
from lightshow.grid import Grid
from lightshow.vdj_db import Track, _norm


def audio(onset, total=256):
    return {"step": .25, "low": [.12] * onset + [.82] * (total - onset),
            "rms": [.38] * onset + [.74] * (total - onset)}


def hits(onset, count=8):
    return [[1 + (onset + i) / 4, .82] for i in range(count)]


def test_refine_preserves_subbeat_onset_instead_of_rounding_it():
    actual, evidence = refine([68], audio(65), hits(64.93))
    assert actual == pytest.approx([64.93])
    assert evidence[0].kicks == 4
    assert evidence[0].bass_before == .12
    assert evidence[0].bass_after == .82


def test_early_bass_pickup_and_roll_do_not_win_over_sustained_drop():
    music = audio(68)
    music["low"][64] = .86
    roll = [[1 + (64 + delta) / 4, .9] for delta in (0, .13, .26)]
    assert refine([66], music, roll + hits(68))[0] == [68]


def test_abstains_when_energy_does_not_confirm_or_kicks_are_missing():
    track = audio(68)
    track["rms"][68:] = [.12] * (len(track["rms"]) - 68)
    for music, kicks in ((track, hits(68)), (audio(68), []), ({"step": .5}, hits(68))):
        assert refine([67], music, kicks) == ([67], [None])
    assert refine([], audio(68), hits(68)) == ([], [])


def test_keeps_two_nearby_candidates_from_claiming_same_onset():
    actual, evidence = refine([65, 69], audio(68), hits(68))
    assert actual == [65, 68]
    assert evidence[0] is None


def test_maximises_one_to_one_pairs_before_minimising_error():
    assert pair_errors([10, 14], [6.5, 11]) == (-3.5, -3)
    assert pair_errors([10], [10.7, 9.8]) == pytest.approx((-.2,))
    assert pair_errors([10], [14.01]) == ()


def test_report_counts_unpaired_predictions_and_uses_separate_tight_matching():
    score = Score()
    score.add([10, 14], [6.5, 10.1])
    score.add([50], [55])
    assert score.summary() == {
        "tracks": 2, "references": 3, "predictions": 3, "hits_within_1_beat": 1,
        "paired_within_4_beats": 2, "missed_reference_markers": 1, "extra_predictions": 1,
        "median_absolute_error_beats": 3.7,
    }


def test_reads_caches_only_and_keeps_paths_out_of_summary(tmp_path):
    grid = Grid(120, .15)
    path = r"Q:\Not present\private-track.wav"
    stamp = {"version": 1, "size": 20, "mtime": 1, "bpm": 120, "first_beat": .15}
    energy = audio(66)
    energy["low"][:32] = [.90] * 32
    energy_record = {"track": path, "stamp": stamp, "energy": energy}
    kicks_record = {"track": path, "stamp": stamp | {"beats": 1}, "beats": {"kick": hits(66)}}
    (tmp_path / "sample.energy.json").write_text(json.dumps(energy_record), encoding="utf-8")
    (tmp_path / "sample.beats.json").write_text(json.dumps(kicks_record), encoding="utf-8")
    (tmp_path / "stale.energy.json").write_text(json.dumps(
        energy_record | {"stamp": stamp | {"bpm": 121}}), encoding="utf-8")
    track = Track(grid, 128, [(grid.seconds_at(9), grid.seconds_at(17.5))], path)
    before = {f.name: f.read_bytes() for f in tmp_path.iterdir()}
    report = evaluate(tmp_path, {_norm(path): track})
    assert report["coverage"]["cache_files"] == 2
    assert report["coverage"]["invalid_or_grid_mismatch"] == 1
    assert report["coverage"]["confirmed"] == 1
    assert report["tracks_with_cached_kicks"]["candidate_or_bass_fallback"]["hits_within_1_beat"] == 1
    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == before
    assert "private-track" not in json.dumps(report)
