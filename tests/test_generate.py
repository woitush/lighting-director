import pytest

from lightshow.analysis import Section
from lightshow.autoloops_bank import autoloop_bank
from lightshow.effects import EFFECTS, Ctx, FixtureState
from lightshow.generate import STYLES, generate
from lightshow.grid import Grid
from lightshow.show import validate

PATH = r"H:\Pietro - NOKTURN (Extended).mp3"
GRID = Grid(bpm=128.0, first_beat=0.03)
SECTIONS = [Section("intro", 1, 17), Section("groove", 17, 49), Section("break", 49, 57), Section("build", 57, 65),
            Section("drop", 65, 81), Section("break", 81, 85), Section("build", 85, 89), Section("drop", 89, 105),
            Section("break", 105, 109), Section("build", 109, 113), Section("drop", 113, 129), Section("outro", 129, 145)]


@pytest.fixture
def show(rig):
    return generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "bigroom")


def loops_at(show, bar):
    return [i for i in show.items if i.effect == "autoloop" and i.start_bar <= bar < i.end_bar]


def test_every_bar_has_exactly_one_autoloop(show):
    for bar in range(1, 145):
        assert len(loops_at(show, bar + 0.5)) == 1, bar
    assert all(i.layer == "auto" for i in show.items)


def test_the_show_keeps_every_safety_rule(show, rig):
    assert validate(show, rig) == []


def test_drops_differ_from_each_other_and_the_last_one_is_the_finale(show):
    names = [loops_at(show, bar)[0].params["loop"]["name"] for bar in (65.5, 89.5, 113.5)]
    assert names[0] != names[1] != names[2]
    assert names[2] == STYLES["bigroom"]["finale"]


def test_intro_and_breaks_are_calmer_than_drops(show):
    intro, drop = loops_at(show, 2)[0].params["loop"], loops_at(show, 66)[0].params["loop"]
    assert intro["name"] in STYLES["bigroom"]["intro"] and drop["name"] in STYLES["bigroom"]["drop"] + [STYLES["bigroom"]["finale"]]
    assert loops_at(show, 50)[0].params["loop"]["pars_level"] < drop["pars_level"]


def test_build_rises_and_its_heads_speed_up(show):
    first, second = loops_at(show, 58)[0], loops_at(show, 62)[0]
    assert first.params["ramp"][0] < second.params["ramp"][1]
    assert second.params["loop"]["heads"]["cycle"] < first.params["loop"]["heads"]["cycle"]


def test_each_drop_lands_with_a_hit_and_a_strobe_beat_before_it(show):
    hits = [i for i in show.items if i.effect == "hit"]
    strobes = [i for i in show.items if i.effect == "strobe"]
    assert {h.start_bar for h in hits} == {65, 89, 113}
    assert all(s.end_bar in (65, 89, 113) and s.end_bar - s.start_bar == 0.25 for s in strobes)
    assert len(strobes) >= 2


def test_same_track_gives_the_same_show_and_styles_differ(rig):
    a = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "bigroom")
    b = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "bigroom")
    assert [(i.effect, i.start_bar, i.params.get("loop", {}).get("name")) for i in a.items] == \
           [(i.effect, i.start_bar, i.params.get("loop", {}).get("name")) for i in b.items]
    disco = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "disco")
    assert not [i for i in disco.items if i.effect == "strobe"]
    assert disco.track["style"] == "disco"


def test_autoloop_effect_paints_the_loop_and_ramps_it(rig, show):
    item = loops_at(show, 58)[0]
    start = {k: FixtureState() for k in rig.fixtures}
    EFFECTS["autoloop"](Ctx(rig, start, item.params, item.start_bar, item))
    late = {k: FixtureState() for k in rig.fixtures}
    EFFECTS["autoloop"](Ctx(rig, late, item.params, item.end_bar - 1, item))      # same beat phase, 3 bars on
    total = lambda f: sum(s.intensity for k, s in f.items() if k.startswith("par"))
    assert 0 < total(start) < total(late)
