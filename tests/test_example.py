"""The example track and its show: made here, nobody's recording, and good to look at without any lamps."""
import wave

import numpy as np
import pytest

from lightshow import example
from lightshow.agent import open_library
from lightshow.audio import compute_energy, per_bar, sections_from_bass
from lightshow.autoloops_bank import autoloop_bank
from lightshow.engine import render
from lightshow.show import validate
from lightshow.vdj_db import _norm, load_tracks


@pytest.fixture(scope="module")
def track():
    said = []
    example.make(said.append)
    example.make(said.append)                                    # the second time there is nothing to do
    assert len(said) == 1
    return load_tracks(example.DATABASE)[_norm(str(example.AUDIO))]


def test_the_track_is_a_file_with_a_beat_grid_and_no_clipping(track):
    with wave.open(str(example.AUDIO)) as file:
        sound = np.frombuffer(file.readframes(file.getnframes()), "<i2")
        assert file.getnframes() / file.getframerate() == pytest.approx(example.LENGTH_S, abs=0.01)
    assert 0.2 < np.abs(sound).max() / 32767 < 0.99
    assert track.grid.bpm == pytest.approx(128, abs=0.01) and track.length_s == pytest.approx(example.LENGTH_S, abs=0.01)


def test_the_program_hears_its_drops_where_they_are(track, tmp_path):
    parts = sections_from_bass(per_bar(compute_energy(tmp_path, track)))
    assert {s.start_bar for s in parts if s.kind == "drop"} == {a for kind, a, _ in example.PARTS if kind == "drop"}


def test_its_show_keeps_the_rules_and_the_drops_are_the_brightest(rig):
    show = example.show(rig, autoloop_bank())
    assert validate(show, rig) == []

    def bright(a, b):
        at = [render(show, rig, show.grid.seconds_at(a + (b - a) * n / 60)) for n in range(60)]
        return sum(s.intensity for frame in at for s in frame.values()) / 60
    level = {(kind, a): bright(a, b) for kind, a, b in example.PARTS}
    assert min(v for (k, _), v in level.items() if k == "drop") > 1.5 * max(v for (k, _), v in level.items() if k == "break")


def test_the_library_has_it_without_virtualdj(track):
    assert any(t.path == str(example.AUDIO) for t in open_library().tracks.values())
