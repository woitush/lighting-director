import copy

import numpy as np
import pytest

from lightshow.analysis import Section
from lightshow.autoloops_bank import autoloop_bank
from lightshow.effects import HEADS, PARS
from lightshow.engine import render
from lightshow.generate import generate
from lightshow.grid import Grid
from lightshow.reprises import stage_reprises
from lightshow.show import Item, validate

GRID = Grid(128, 0)
DROPS = (9, 25, 41)


@pytest.fixture
def show(rig):
    sections = [Section("intro", 1, 9), Section("drop", 9, 17), Section("break", 17, 25),
                Section("drop", 25, 33), Section("break", 33, 41), Section("drop", 41, 49),
                Section("outro", 49, 57)]
    return generate("test.mp3", sections, GRID, rig, autoloop_bank(), "bigroom")


def heard(repeat=DROPS):
    notes = np.random.default_rng(42).normal(size=(56, 48))
    theme = notes[8:16].copy()
    for start in repeat:
        notes[start - 1:start + 7] = theme
    return {"notes": notes.tolist(), "melody": [0.8] * len(notes)}


def drop_loop(show, start):
    return next(i for i in show.items if i.effect == "autoloop" and i.start_bar == start)


def test_repeated_music_keeps_colour_and_grows_with_a_real_render(rig, show):
    original = copy.deepcopy(show)
    staged, groups = stage_reprises(show, heard())
    assert show == original
    assert validate(staged, rig) == []
    assert [i for i in staged.items if i.effect != "autoloop"] == [i for i in show.items if i.effect != "autoloop"]
    assert groups == [{"start_bar": 9, "end_bar": 17, "occurrences": [
        {"start_bar": 9, "end_bar": 17, "role": "first"},
        {"start_bar": 25, "end_bar": 33, "role": "return"},
        {"start_bar": 41, "end_bar": 49, "role": "finale"},
    ]}]

    frames = [render(staged, rig, GRID.seconds_at(start + 0.6)) for start in DROPS]
    for key in (*PARS, *HEADS):
        assert all(frame[key].color == frames[0][key].color for frame in frames)
    first, returning, finale = [sum(frame[key].intensity for key in HEADS) for frame in frames]
    assert first < returning < finale
    assert len({frame[HEADS[0]].target for frame in frames}) == 3
    assert all(frames[-1][key].intensity > 0.8 for key in PARS)
    assert drop_loop(staged, 9).params["loop"]["pars"] == "static"
    assert drop_loop(staged, 25).params["loop"]["pars"] == "breathe"
    assert stage_reprises(staged, heard()) == (staged, groups)


@pytest.mark.parametrize("reason", ["manual", "style", "pin", "scoped", "owner"])
def test_a_protected_drop_keeps_all_its_existing_items(show, reason):
    block = drop_loop(show, 25)
    if reason == "manual":
        show.items.append(Item("reczne", "uv", 26, 28, {"level": 1}))
    elif reason == "style":
        show.track["style_blocks"] = [{"start_bar": 26, "end_bar": 28, "style": "disco"}]
    elif reason == "pin":
        show.track["director_pins"] = [{"start": 26, "end": 28, "group": "pars"}]
    elif reason == "scoped":
        block.params["director_scope"] = [[25, 33, ["par_rgb_a"]]]
    else:
        block.params["own"] = True

    staged, groups = stage_reprises(show, heard())
    assert [r["start_bar"] for r in groups[0]["occurrences"]] == [9, 41]
    assert [i for i in staged.items if i.start_bar < 33 and i.end_bar > 25] == [
        i for i in show.items if i.start_bar < 33 and i.end_bar > 25
    ]


def test_no_guess_without_matching_usable_melody(show):
    assert stage_reprises(show, None) == (show, [])
    assert stage_reprises(show, heard(repeat=(9,))) == (show, [])
    analysis = heard()
    analysis["melody"][:] = [0.0] * len(analysis["notes"])
    assert stage_reprises(show, analysis) == (show, [])


def test_a_learned_fragment_keeps_its_colour_and_relative_phase(show):
    first = drop_loop(show, 9)
    first.params["loop"]["phrase"] = {"fragment": "theme", "start": 17, "bars": 8, "skip": 1}
    original_return = drop_loop(show, 25)
    original_return.end_bar = 29
    show.items.append(Item("auto", "autoloop", 29, 33, copy.deepcopy(original_return.params)))
    staged, groups = stage_reprises(show, heard())
    assert groups
    assert drop_loop(staged, 25).params["loop"]["phrase"] == {"fragment": "theme", "start": 17, "bars": 8, "skip": 1}
    assert drop_loop(staged, 29).params["loop"]["phrase"]["skip"] == 5
