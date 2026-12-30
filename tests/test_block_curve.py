"""What the owner asked for on 29.12.2026: a strength curve in any block, "Jasność" over the home lamps, their tempo,
a laser that blinks on the beat, and no longest time on his own strobes and lasers."""

import json

import pytest

from conftest import CALIBRATION, FIXTURES, LAYOUT, MOVE
from lightshow import curve
from lightshow.editor import EditorError
from lightshow.engine import render, to_dmx
from lightshow.home_show import GROUPS as HOME, HomeShow
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show, validate
from lightshow.vdj_db import Track
from lightshow.warden import Warden

PATH = r"H:\Track.mp3"
BUILD = [[0, 0.1], [0.75, 0.1], [1, 1.0]]


@pytest.fixture
def live(tmp_path):
    rig = Rig.load(FIXTURES, LAYOUT, CALIBRATION)
    lv = Live(load_show(MOVE), rig, rig.cal, code="1")
    lv.shows_dir, lv.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    grid = lv.show.grid
    lv.show = Show({"path": PATH, "sections": [{"kind": "groove", "start_bar": 1, "end_bar": 101}]}, grid, [])
    lv.tracks = {PATH.lower(): Track(grid, grid.seconds_at(101), [], PATH)}
    lv._track_show = lambda path, proposal=True: lv.show
    return lv


def mine(effect, start, end, **params):
    return Item("reczne", effect, start, end, params)


def at(live, bar):
    return render(live.show, live.rig, live.show.grid.seconds_at(bar))


def home(live, bar):
    lamps = [{"key": f"{g}_{n}", "kind": kind} for g, kind in HOME.items() for n in range(3)]
    return HomeShow(lamps, live.rig).shine(live.show, bar)


def bright(shine):
    return max(max(rgb) for rgb in shine.values())


# ---- the curve itself
def test_a_curve_goes_straight_between_its_points_and_may_step():
    assert [curve.at(BUILD, x) for x in (0, 0.5, 0.75, 1)] == [0.1, 0.1, 0.1, 1.0]
    assert curve.at(BUILD, 0.875) == pytest.approx(0.55)
    step = [[0, 0.2], [0.5, 0.2], [0.5, 1], [1, 1]]
    assert (curve.at(step, 0.49), curve.at(step, 0.51)) == (0.2, 1)


@pytest.mark.parametrize("wrong", [[], [[0, 1]], [[0, 1], [1, 2]], [[0.5, 1], [0.2, 1]], [[0, True], [1, 1]], "x", [[0, 1]] * 40])
def test_what_is_no_curve_is_refused(live, wrong):
    assert curve.problem(wrong)
    show = Show({"path": PATH}, live.show.grid, [mine("hit", 1, 2, fixtures=["cob_1"], curve=wrong)])
    assert not wrong or any("krzywa" in e for e in validate(show, live.rig))


def test_a_cut_curve_plays_on_as_it_did():
    left, right = curve.part(BUILD, 0, 0.5), curve.part(BUILD, 0.5, 1)
    for x in (0.1, 0.3, 0.6, 0.8, 0.9):
        half = curve.at(left, x * 2) if x < 0.5 else curve.at(right, (x - 0.5) * 2)
        assert half == pytest.approx(curve.at(BUILD, x), abs=1e-5)


# ---- in the blocks
def test_a_minute_of_his_own_strobe_builds_along_its_curve(live):
    long = 60 / live.show.grid.seconds_per_bar
    live.show.items = [mine("strobe", 1, 1 + long, fixtures=["cob_1", "cob_2"], hz=10.0, curve=BUILD)]
    assert not validate(live.show, live.rig)
    peak = lambda x: max(at(live, 1 + long * x + n * 0.004)["cob_1"].intensity for n in range(30))
    assert peak(0.2) == pytest.approx(0.1) and peak(0.6) == pytest.approx(0.1) and peak(0.99) > 0.9


def test_a_colour_block_with_a_curve_dims_only_its_lamps_and_not_his_flash(live):
    live.show.items = [Item("auto", "hit", 1, 9, {"fixtures": ["par_rgb_a", "cob_1"]}),
                       mine("palette", 1, 9, par_colors=["#ff0000"] * 6, head_colors=["#ff0000"] * 4, par_level=1.0, head_level=1.0,
                            target="pars", only=["color"], curve=[[0, 0], [1, 1]])]
    frame = at(live, 5)
    assert frame["par_rgb_a"].intensity == pytest.approx(0.5) and frame["cob_1"].intensity == 1.0
    live.show.items.append(mine("hit", 4, 6, fixtures=["par_rgb_a"]))
    assert at(live, 5)["par_rgb_a"].intensity == 1.0


def test_a_later_colour_block_without_a_curve_takes_over(live):
    colours = dict(par_colors=["#ff0000"] * 6, head_colors=["#ff0000"] * 4, par_level=1.0, head_level=1.0, target="pars", only=["color"])
    live.show.items = [Item("auto", "hit", 1, 9, {"fixtures": ["par_rgb_a"]}), mine("palette", 1, 9, **colours, curve=[[0, 0.2], [1, 0.2]]),
                       mine("palette", 4, 9, **colours)]
    assert at(live, 3)["par_rgb_a"].intensity == pytest.approx(0.2) and at(live, 5)["par_rgb_a"].intensity == 1.0


# ---- "Jasność" and the home lamps
def test_brightness_over_the_whole_stage_dims_the_home_lamps_too(live):
    live.show.items = [mine("home", 1, 9, look="color", lamps=list(HOME), level=1.0)]
    full = bright(home(live, 5))
    live.show.items.append(mine("fade", 1, 9, **{"from": 1.0, "to": 0.0}, groups=["heads", "pars", "cob"]))
    assert bright(home(live, 5)) == pytest.approx(full / 2) and bright(home(live, 8.99)) < 0.01 * full
    live.show.items[-1].params["home"] = False                       # taken off them
    assert bright(home(live, 5)) == pytest.approx(full)
    live.show.items[-1].params |= {"groups": ["home"], "home": True}
    assert bright(home(live, 5)) == pytest.approx(full / 2)


def test_the_page_sees_and_sets_the_home_lamps_of_a_brightness_block(live):
    ed = live.editor()
    number = ed.add_fade(PATH, 2, 6)
    groups = lambda: ed.state(PATH)["items"][number]["groups"]
    assert groups() == ["heads", "pars", "cob", "home"]
    ed.set_fade(PATH, number, groups=["heads", "pars", "cob"])
    assert groups() == ["heads", "pars", "cob"]
    ed.set_fade(PATH, number, groups=["home"])
    assert groups() == ["home"] and not validate(live.show, live.rig)
    at(live, 3)
    ed.tune(PATH, number, {"curve": BUILD})
    assert (live.show.items[number].params["from"], live.show.items[number].params["to"]) == (0.1, 1.0)
    ed.set_fade(PATH, number, level_from=0.5)
    assert "curve" not in live.show.items[number].params


# ---- the tempo of the home lamps
@pytest.mark.parametrize("tempo", [2, 1, 0.5, 0.25, 0.125, 0.0625])
def test_the_flash_comes_once_every_tempo(live, tempo):
    live.show.items = [mine("home", 1, 9, look="hit", lamps=["spots"], level=1.0, tempo=tempo)]
    seen = [bright(home(live, 1 + n / 128 + 1e-4)) for n in range(256)]
    flashes = sum(b > a + 0.2 * max(seen) for a, b in zip(seen, seen[1:]))
    assert flashes == round(2 / tempo) - 1


@pytest.mark.parametrize("look", ["wave", "swap", "pulse", "rainbow", "drift"])
def test_a_quicker_tempo_makes_every_moving_look_quicker(live, look):
    def way(tempo):
        live.show.items = [mine("home", 1, 9, look=look, lamps=["spots"], level=1.0, colors=["#ff0000", "#0000ff"], **({"tempo": tempo} if tempo else {}))]
        frames = [home(live, 1 + n / 64) for n in range(128)]
        return sum(abs(a - b) for f, g in zip(frames, frames[1:]) for k in f for a, b in zip(f[k], g[k]))
    assert way(4) < way(1) < way(0.25)


def test_a_tempo_that_is_none_of_them_is_refused(live):
    ed = live.editor()
    number = ed.add_home(PATH, 2, 6)
    ed.set_home(PATH, number, {"tempo": 0.25})
    assert ed.state(PATH)["items"][number]["tempo"] == 0.25
    for wrong in (0.3, 0, -1, "1", True):
        with pytest.raises(EditorError):
            ed.set_home(PATH, number, {"tempo": wrong})
    ed.set_home(PATH, number, {"tempo": None})
    assert ed.state(PATH)["items"][number]["tempo"] is None


# ---- the laser
def test_a_laser_blinks_on_the_beat(live):
    live.show.items = [mine("laser", 1, 9, laser="laser_green", blink=0.25)]
    assert not validate(live.show, live.rig)
    first = live.rig.fixtures["laser_green"].start - 1
    lit = lambda cal: [any(to_dmx(at(live, 3 + n / 8 + 0.01), live.rig, cal)[first:first + 8]) for n in range(4)]
    assert lit(live.sim_cal) == [True, False, True, False]


def test_a_real_laser_blinks_only_once_tried_and_never_swings_its_beam(live):
    live.show.items = [mine("laser", 1, 9, laser="laser_green", blink=0.25)]
    entry = {"laser": "laser_green", "channels": {"1": 114, "2": 9, "6": 127}}
    cal, first = {**live.cal, "lasers": {"approved": [entry]}}, live.rig.fixtures["laser_green"].start - 1
    sent = lambda: [list(to_dmx(at(live, 3 + n / 8 + 0.01), live.rig, cal)[first:first + 6]) for n in range(2)]
    assert sent() == [[114, 9, 0, 0, 0, 127]] * 2                      # not tried yet: steady
    entry["off_channel"] = 1
    assert sent() == [[114, 9, 0, 0, 0, 127], [0, 9, 0, 0, 0, 127]]    # the aim stays


def test_his_own_laser_shines_on_and_the_automations_goes_out(live):
    for layer, stays in (("reczne", True), ("auto", False)):
        live.show.items = [Item(layer, "laser", 1, 90, {"laser": "laser_green"})]
        warden, frame = Warden(), None
        for n in range(1200):                                        # half a minute
            frame = at(live, 1 + n * 0.025 / live.show.grid.seconds_per_bar)
            warden.step(frame, live.rig, n * 0.025, live.show.grid.seconds_per_bar)
        assert (frame["laser_green"].intensity > 0) is stays


# ---- setting them
def test_tune_sets_what_the_block_may_have_and_undo_brings_it_back(live):
    ed = live.editor()
    ed.show(PATH)
    live.show.items[:] = [mine("strobe", 2, 6, fixtures=["cob_1"], hz=10.0, lane="Rec 3"), mine("laser", 2, 6, laser="laser_green", lane="Laser"),
                          Item("auto", "autoloop", 1, 9, {"loop": {"name": "x"}})]
    ed.tune(PATH, 0, {"curve": BUILD}); ed.tune(PATH, 0, {"hz": 5}); ed.tune(PATH, 1, {"blink": 0.125})
    assert live.show.items[0].params["curve"] == BUILD and live.show.items[0].params["hz"] == 5 and live.show.items[1].params["blink"] == 0.125
    for number, wrong in ((0, {"blink": 1}), (0, {"hz": 40}), (0, {"curve": [[0, 5], [1, 1]]}), (1, {"curve": BUILD}), (1, {"blink": 0.3}), (2, {"curve": BUILD}), (0, {})):
        with pytest.raises(EditorError):
            ed.tune(PATH, number, wrong)
    ed.tune(PATH, 0, {"curve": None})
    assert "curve" not in live.show.items[0].params
    json.dumps(ed.state(PATH)["items"][:2])


def test_a_split_block_keeps_its_curve(live):
    ed = live.editor()
    ed.show(PATH)
    live.show.items[:] = [mine("strobe", 2, 6, fixtures=["cob_1"], hz=10.0, lane="Rec 3", curve=BUILD)]
    ed.split_items(PATH, [0], 5)
    a, b = sorted(live.show.items, key=lambda i: i.start_bar)
    assert curve.level(a, 4.5) == pytest.approx(0.1) and curve.level(b, 5.5) == pytest.approx(0.55, abs=1e-4)


def test_the_rest_of_a_blocks_settings(live):
    ed = live.editor()
    ed.show(PATH)
    colours = dict(par_colors=["#ff0000"] * 6, head_colors=["#ff0000"] * 4, par_level=1.0, head_level=1.0, target="heads", only=["color"], palette="Deep Red")
    live.show.items[:] = [mine("strobe", 2, 6, fixtures=["cob_1"], hz=10.0, lane="Rec 3"), mine("laser", 2, 6, laser="laser_green", lane="Laser", label="laser zielony"),
                          mine("move", 2, 6, position="dj", motion="stop", cycle=2, step=False, phase="together", size="medium", level=0.9, color="#ffffff", lane="Rec 1", label="DJ", only=["target"]),
                          mine("palette", 2, 6, lane="Rec 2", label="Deep Red", **colours)]
    ed.tune(PATH, 0, {"lamps": ["pars", "heads"], "color": "#ff0000"})
    ed.tune(PATH, 1, {"laser": "laser_rgb"})
    ed.tune(PATH, 2, {"move": {"motion": "circle", "cycle": 0.5, "size": "large"}})
    ed.tune(PATH, 3, {"colors": ["#00ff00", "#0000ff"]})
    strobe, laser, move, palette = ed.state(PATH)["items"]
    assert (strobe["on"], strobe["color"]) == (["heads", "pars"], "#ff0000")
    assert (laser["laser"], laser["label"]) == ("laser_rgb", "laser RGB")
    assert (move["move"]["motion"], move["move"]["cycle"], move["label"]) == ("circle", 0.5, "DJ + CIRCLE")
    assert (palette["swatch"], palette["label"]) == (["#00ff00", "#0000ff"], "własne kolory")
    assert not validate(live.show, live.rig)
    at(live, 3)
    for number, wrong in ((0, {"lamps": []}), (0, {"color": "red"}), (1, {"laser": "cob_1"}), (2, {"move": {"motion": "x"}}), (2, {"move": {"level": 1}}), (3, {"colors": []})):
        with pytest.raises(EditorError):
            ed.tune(PATH, number, wrong)
