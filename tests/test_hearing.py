"""Hearing singing, melody and the same music again; and telling the model which version they play."""
import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from lightshow import hearing
from lightshow.agent import Agent
from lightshow.grid import Grid
from lightshow.hearing import compute_heard, load_heard, mean, same_music, singing, sounds, voice
from lightshow.vdj_db import Track
from test_mcp import PATH, ask, lib                                             # noqa: F401 — fixtures

GRID = Grid(bpm=120.0, first_beat=0.0)                                          # a bar lasts 2 s
SR = 44100


def chord(notes, seconds):
    t = np.arange(int(SR * seconds)) / SR
    return sum(np.sin(2 * np.pi * 440 * 2 ** ((n - 69) / 12) * k * t) / k for n in notes for k in (1, 2, 3)) * 0.05


def drums(seconds):
    rng, out = np.random.default_rng(1), np.zeros(int(SR * seconds))
    for k in range(int(seconds * 2)):
        n = int(SR * 0.08)
        out[int(k * SR / 2):][:n] += rng.normal(size=n) * np.exp(-np.arange(n) / 600) * 0.3
    return out


@pytest.fixture
def song(tmp_path):
    a, b = [57, 60, 64], [53, 57, 60]
    tune = np.concatenate([chord(x, 1) for x in (a, b) * 4])
    other = np.concatenate([chord(x, 1) for x in ([50, 54, 57], [55, 59, 62]) * 4])
    sound = np.concatenate([drums(8), tune, other, tune]) + 1e-4                 # 4 bars each
    path = tmp_path / "song.wav"
    sf.write(path, np.stack([sound, sound], 1), SR)
    return Track(GRID, 32.0, [], str(path))


def test_melody_chords_and_the_same_music_again(song, tmp_path):
    heard = compute_heard(tmp_path / "an", song)
    assert {len(heard[k]) for k in ("vocals", "melody", "moves", "highs", "notes")} == {16}
    assert mean(heard["melody"], 1, 5) < 0.25 < 0.6 < mean(heard["melody"], 5, 17)
    assert "hardly any melody" in sounds(heard, 1, 5) and not any("hardly" in s for s in sounds(heard, 5, 9))
    assert same_music(heard, [(1, 5), (5, 9), (9, 13), (13, 17)]) == [None, None, None, 1]


def test_it_is_kept_until_the_file_or_the_grid_changes(song, tmp_path, monkeypatch):
    heard = compute_heard(tmp_path / "an", song)
    monkeypatch.setattr(hearing, "listen", lambda *a: 1 / 0)
    assert compute_heard(tmp_path / "an", song) == heard
    moved = Track(Grid(bpm=120.0, first_beat=0.5), 32.0, [], song.path)
    assert load_heard(tmp_path / "an", moved) is None and compute_heard(tmp_path / "an", moved) is None


def test_silence_mono_and_a_missing_file(tmp_path):
    sf.write(tmp_path / "cisza.wav", np.zeros(SR * 4), SR)
    heard = compute_heard(tmp_path / "an", Track(GRID, 4.0, [], str(tmp_path / "cisza.wav")))
    assert heard["melody"] == [0.0, 0.0] and all(np.isfinite(heard["vocals"]))
    assert compute_heard(tmp_path / "an", Track(GRID, 4.0, [], str(tmp_path / "nie ma.wav"))) is None


def test_the_net_still_tells_a_voice_from_instruments():
    """Measured half seconds of tracks that exist with and without the singer; the net never learned from them."""
    known = np.load(Path(__file__).parent / "data" / "voice_exam.npz")
    said = voice(known["features"].astype("float32")) >= 0.5
    sung = known["sung"].astype(bool)
    assert said[sung].mean() > 0.85 and said[~sung].mean() < 0.06


def test_singing_as_stretches_of_bars():
    assert singing([0.1, 0.9, 0.9, 0.2, 0.9, 0.1, 0.1, 0.6, 0.1, 0.1, 0.9]) == [[2, 6], [11, 12]]


# ---- what the model gets
def heard_of(bars, sung=(), tune=()):
    row = np.random.default_rng(0).normal(size=(16, 48)).tolist()
    return {"vocals": [float(any(a <= b < c for a, c in sung)) for b in range(1, bars + 1)],
            "melody": [0.8 if any(a <= b < c for a, c in tune) else 0.1 for b in range(1, bars + 1)],
            "moves": [0.2] * bars, "highs": [0.5] * bars, "notes": [row[b % 16] for b in range(bars)]}


def test_the_model_is_told_where_somebody_sings(ask, monkeypatch):               # noqa: F811
    monkeypatch.setattr("lightshow.agent.load_heard", lambda *a: heard_of(100, [(33, 49)], [(33, 81)]))
    got = ask("describe_track", path=PATH)
    assert got["singing"] == [[33, 49]] and len(got["melody_per_4_bars"]) == 25
    brk = next(s for s in got["sections"] if s["start_bar"] == 33)
    assert brk["sounds"][0] == "singing" and brk["singing"] == 100 or brk["end_bar"] > 49
    assert ask("propose_show", path=PATH, note="x")["check"]["sections"][0]["sounds"]


def test_without_the_file_nothing_is_made_up(ask):                               # noqa: F811
    got = ask("describe_track", path=PATH)
    assert got["singing"] is None and "sounds" not in got["sections"][0]


def test_the_version_that_is_played_comes_first(lib):                                  # noqa: F811
    names = [r"H:\Pietro - Here (Remix).mp3", r"H:\Pietro - Here (Radio Edit).mp3", r"H:\Pietro - Here (Extended).mp3"]
    lib.tracks = {n.lower(): Track(Grid(bpm=b, first_beat=0.0), 208.0, [], n) for n, b in zip(names, (128, 64.5, 128))}
    rows = [{"path": names[1], "play_count": 4, "last_play": 1768046400, "key": "C#m"}, {"path": names[2], "play_count": 1, "last_play": 1700000000}]
    from lightshow.mcp_server import call
    agent = Agent(lib, rows=rows)
    found = call(lib, "list_tracks", {"query": "pietro here"}, agent)
    assert [t["path"] for t in found["tracks"]] == [names[1], names[2], names[0]]
    assert found["tracks"][0]["plays"] == 4 and found["tracks"][0]["last_played"] == "2026-01-10" and found["tracks"][0]["length"] == "3:28"
    assert found["tracks"][2]["plays"] == 0 and "plays" in found["versions"]
    told = agent.describe(names[1])
    assert "bar 1" not in str(told.get("lead_in_note")) and "two ordinary bars" in told["bpm_note"] and told["key"] == "C#m (minor)"
    assert "bpm_note" not in agent.describe(names[0])
