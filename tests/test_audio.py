"""Step B: reading the music itself (loudness and bass per quarter bar), breaks from where the kick drops out."""
import json

import numpy as np
import pytest
import soundfile as sf

from conftest import MOVE
from lightshow import audio
from lightshow.analysis import load_sections, save_manual, Section, track_slug
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.vdj_db import Track

GRID = Grid(bpm=128.0, first_beat=0.5)
SR = 22050
BARS = 80                          # bars 1..80; kick except in the break 33..48


def make_track(folder, break_bars=(33, 49), bars=BARS):
    seconds = GRID.seconds_at(bars + 1) + 1.0
    t = np.arange(int(seconds * SR)) / SR
    rng = np.random.default_rng(1)
    signal = 0.03 * rng.standard_normal(t.size)                       # hiss everywhere
    beat = GRID.seconds_per_bar / 4
    in_break = lambda s: GRID.seconds_at(break_bars[0]) <= s < GRID.seconds_at(break_bars[1])
    for k in range(bars * 4):
        start = GRID.first_beat + k * beat
        if in_break(start):
            continue
        i = int(start * SR); n = int(0.2 * SR)
        tt = np.arange(n) / SR
        signal[i:i + n] += 0.8 * np.sin(2 * np.pi * 55 * tt) * np.exp(-tt / 0.08)      # kick
    pad = (t >= GRID.seconds_at(break_bars[0])) & (t < GRID.seconds_at(break_bars[1]))
    signal[pad] += 0.25 * np.sin(2 * np.pi * 440 * t[pad])                              # pad in the break
    path = folder / "Test Artist - Synthetic.wav"
    sf.write(path, np.stack([signal, signal], axis=1).astype("float32"), SR)
    return Track(GRID, seconds, [], str(path))


def per_bar(values):
    return [float(np.mean(values[i:i + 4])) for i in range(0, len(values), 4)]


def test_energy_has_a_value_per_quarter_bar_and_sees_the_kick_drop_out(tmp_path):
    track = make_track(tmp_path)
    energy = audio.compute_energy(tmp_path / "analysis", track)
    assert energy["step"] == 0.25
    assert len(energy["rms"]) == len(energy["low"]) == BARS * 4 + 4       # to the end of the file
    low = per_bar(energy["low"])
    assert min(low[0:32]) > 0.5 and max(low[33:47]) < 0.15 and min(low[48:80]) > 0.5
    assert all(0 <= v <= 1 for v in energy["rms"] + energy["low"])


def test_energy_is_cached_and_redone_when_the_grid_changes(tmp_path, monkeypatch):
    track = make_track(tmp_path)
    folder = tmp_path / "analysis"
    first = audio.compute_energy(folder, track)
    assert (folder / f"{track_slug(track.path)}.energy.json").is_file()
    monkeypatch.setattr(audio, "_read", lambda *a: pytest.fail("read the file again"))
    assert audio.compute_energy(folder, track) == first
    assert audio.load_energy(folder, track) == first
    moved = Track(Grid(128.0, 0.6), track.length_s, [], track.path)
    assert audio.load_energy(folder, moved) is None


def test_missing_or_unreadable_file_gives_no_energy(tmp_path):
    assert audio.compute_energy(tmp_path, Track(GRID, 100.0, [], str(tmp_path / "nope.mp3"))) is None
    bad = tmp_path / "bad.mp3"; bad.write_bytes(b"not audio")
    assert audio.compute_energy(tmp_path, Track(GRID, 100.0, [], str(bad))) is None


def test_breaks_come_from_where_the_kick_drops_out(tmp_path):
    track = make_track(tmp_path)
    energy = audio.compute_energy(tmp_path / "a", track)
    assert audio.break_bars(track, energy) == [(33, 49)]


def test_quiet_intro_and_outro_are_not_breaks(tmp_path):
    track = make_track(tmp_path, break_bars=(1, 17))
    energy = audio.compute_energy(tmp_path / "a", track)
    assert audio.break_bars(track, energy) == []


def test_track_without_markers_gets_sections_from_the_audio(tmp_path):
    track = make_track(tmp_path)
    folder = tmp_path / "analysis"
    energy = audio.compute_energy(folder, track)
    sections = load_sections(folder, track.path, track, energy)
    kinds = {(s.kind, s.start_bar) for s in sections}
    assert ("break", 33) in kinds and ("build", 41) in kinds and ("drop", 49) in kinds
    assert {s.source for s in sections} == {"audio"}


def test_markers_and_your_sections_still_win_over_the_audio(tmp_path):
    track = make_track(tmp_path)
    folder = tmp_path / "analysis"
    energy = audio.compute_energy(folder, track)
    marked = Track(GRID, track.length_s, [(GRID.seconds_at(57), GRID.seconds_at(65))], track.path)
    assert {s.source for s in load_sections(folder, track.path, marked, energy)} == {"vdj"}
    save_manual(folder, track.path, [Section("groove", 1, 81)])
    assert [s.source for s in load_sections(folder, track.path, track, energy)] == ["manual"]


@pytest.fixture
def live(tmp_path):
    rig = Rig.load()
    lv = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    lv.shows_dir, lv.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    track = make_track(tmp_path)
    lv.tracks = {track.path.lower(): track}
    return lv, track


def test_live_reads_the_audio_in_the_background_then_regenerates(live):
    lv, track = live
    first = lv._track_show(track.path)
    assert not any(s["kind"] == "drop" for s in first.track["sections"])      # pattern only for now
    lv.audio_jobs[lv.canonical(track.path)].join(10)
    second = lv._track_show(track.path)
    assert any(s["kind"] == "drop" and s["start_bar"] == 49 for s in second.track["sections"])


def test_editor_state_and_agent_description_carry_the_energy(live):
    lv, track = live
    audio.compute_energy(lv.analysis_dir, track)
    state = lv.editor().state(track.path)
    assert state["energy"]["step"] == 0.25 and len(state["energy"]["low"]) == BARS * 4 + 4
    described = lv.library().describe(track.path)
    assert len(described["energy_per_bar"]) == BARS + 1
