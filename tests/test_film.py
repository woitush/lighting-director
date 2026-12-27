"""A film matched to their file by its bass: another tempo, another start, a hall full of people."""
import json

import numpy as np
import pytest

from lightshow.agent import main
from lightshow.film import match, read_film
from lightshow.grid import Grid
from test_agent import A, agent  # noqa: F401  (fixture)

GRID = Grid(bpm=140.0, first_beat=0.3)


def energy(seed=1, bars=200):
    rng = np.random.default_rng(seed)
    parts = np.repeat(rng.choice([0.05, 0.3, 0.7, 1.0], bars // 4), 4) * rng.uniform(0.8, 1, bars)
    return {"step": 0.25, "low": np.repeat(parts, 4).tolist(), "rms": np.repeat(parts, 4).tolist()}


def film_of(e, tempo, start, length, noise=0.05):
    """Bass per second of a film where the file plays `tempo` times as fast and is at `start` when the film begins."""
    at = start + (np.arange(length) + 0.5) * tempo
    where = (np.array([GRID.bar_at(t) for t in at]) - 1) / 0.25
    low = np.interp(where, np.arange(len(e["low"])), e["low"], left=0, right=0)
    return {"step": 1, "from": 0, "bass": (99 * np.clip(low * 0.7 + 0.1 + np.random.default_rng(5).normal(0, noise, length), 0, 1)).tolist()}


@pytest.mark.parametrize("tempo,start", [(1.0, 0.0), (0.985, 11.7), (1.05, 40.0)])
def test_the_minutes_of_the_film_are_found(tempo, start):
    e = energy()
    got = match(e, GRID, film_of(e, tempo, start, 250))
    assert got["sure"], got
    for film_s in (30, 120, 220):
        assert abs(got["start"] + got["tempo"] * film_s - (start + tempo * film_s)) < 0.6


def test_a_track_in_the_middle_of_a_long_set():
    e = energy()
    piece, rng = film_of(e, 1.02, 0.0, 330), np.random.default_rng(9)
    before = (99 * np.repeat(rng.choice([0.1, 0.6, 0.9], 100), 7)).tolist()
    got = match(e, GRID, piece | {"bass": before + piece["bass"] + before})
    assert got["sure"] and abs(got["start"] + got["tempo"] * 800 - 1.02 * 100) < 1


def test_another_track_is_not_forced_to_fit():
    assert not match(energy(1), GRID, film_of(energy(2), 1.0, 0.0, 250))["sure"]


def test_a_film_without_bass_or_too_short_is_refused():
    for bass in ([0] * 200, [50] * 200, [10, 90] * 10):
        with pytest.raises(ValueError):
            match(energy(), GRID, {"step": 1, "from": 0, "bass": bass})


def test_what_the_browser_heard_is_read_from_a_file(tmp_path):
    file = tmp_path / "f.json"
    file.write_text('{"step": 1, "from": 0, "bass": "1 2 30"}', encoding="utf-8")
    assert read_film(file)["bass"] == [1, 2, 30]
    file.write_text("no", encoding="utf-8")
    with pytest.raises(ValueError):
        read_film(file)


def test_the_command_gives_every_part_its_minute_in_the_film(agent, tmp_path, monkeypatch, capsys):
    e, grid = energy(bars=108), agent.lib.tracks[A.lower()].grid
    monkeypatch.setattr("lightshow.agent.load_energy", lambda folder, track: e)
    monkeypatch.setitem(film_of.__globals__, "GRID", grid)
    file = tmp_path / "film.json"
    file.write_text(json.dumps(film_of(e, 1.0, 10.0, 170)), encoding="utf-8")
    assert main(["match", A, "--film", str(file)], agent) == 0
    got = json.loads(capsys.readouterr().out)
    part = next(p for p in got["sections"] if p["kind"] == "break")
    assert got["sure"] and part["time"] == "1:30" and part["film"] in ("1:19", "1:20", "1:21")
    assert got["sections"][0]["film"] is None                       # it plays before the film begins
