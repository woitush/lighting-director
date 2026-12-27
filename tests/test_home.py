"""Hue and Govee as the room's background: calm colour from what the show plays, never a flash."""
import json

import pytest

from conftest import MOVE
from lightshow.effects import HEADS, PARS, FixtureState
from lightshow.home import HomeLights
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import load_show

LAMPS = [{"key": "hue1", "name": "Hue1", "kind": "spot", "pos": [1.0, 0.5, 2.6]},
         {"key": "hue2", "name": "Hue2", "kind": "spot", "pos": [4.5, 3.5, 2.6]},
         {"key": "hexa", "name": "Hexa", "kind": "hexa", "pos": [2.5, 0.0, 1.6], "wall": "A"}]


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


def frame(rig, color=(1.0, 0.0, 0.0), level=1.0, **more):
    out = {k: FixtureState() for k in rig.fixtures}
    for k in (*PARS, *HEADS):
        out[k] = FixtureState(intensity=level, color=color, **more)
    return out


def settle(home, picture, start=0.0, seconds=6.0):
    for n in range(int(seconds * 40)):
        got = home.step(picture, start + n / 40)
    return got


def test_takes_the_colour_and_the_brightness_of_the_show(rig):
    home = HomeLights(LAMPS, rig)
    red, dim = settle(home, frame(rig)), settle(home, frame(rig, level=0.3), 10)
    assert red["hue1"][0] > 0.5 and red["hue1"][1] == red["hue1"][2] == 0
    assert 0 < dim["hue1"][0] < red["hue1"][0] / 2
    assert settle(home, frame(rig, level=0.0), 20)["hue1"] == pytest.approx((0, 0, 0), abs=0.01)


def test_each_lamp_follows_the_fixtures_beside_it(rig):
    picture = frame(rig, (0.0, 0.0, 1.0))
    for key in ("par_rgb_a", "par_rgb_b", "head_2"):                     # by the console: red
        picture[key].color = (1.0, 0.0, 0.0)
    got = HomeLights(LAMPS, rig).target(picture)
    assert got["hue1"][0] > got["hue1"][2] and got["hue2"][2] > got["hue2"][0]


def test_changes_are_smooth_and_a_strobe_never_reaches_them(rig):
    home = HomeLights(LAMPS, rig)
    settle(home, frame(rig, level=0.2))
    before = home.step(frame(rig, level=0.2), 6.0)["hue1"][0]
    after = home.step(frame(rig, level=1.0), 6.025)["hue1"][0]
    assert 0 < after - before < 0.12                                     # one frame later: only a little brighter
    calm = settle(home, frame(rig, level=0.4), 7)["hue1"]
    values = [home.step(frame(rig, (1.0, 1.0, 1.0), strobe_hz=10.0), 13 + n / 40)["hue1"] for n in range(80)]
    assert all(v == pytest.approx(calm) for v in values)                 # the strobe is left to the DMX lamps


def test_no_lamps_or_a_bad_one_never_stops_the_program(rig):
    for lights in ([], {}, None, [{"key": "x"}], [LAMPS[0] | {"pos": [1, "a", 2]}]):
        assert HomeLights.make(lights, rig).lamps == []
    assert [l["key"] for l in HomeLights.make([*LAMPS, LAMPS[0] | {"key": "x", "in_room": False}], rig).lamps] == ["hue1", "hue2", "hexa"]


def test_the_page_gets_them_and_the_dmx_frame_does_not_change(rig):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    live.home = HomeLights([], rig)
    plain = live.frames(1.0)
    assert "home" not in json.loads(live.event(1.0, plain[0]))
    live.home = HomeLights(LAMPS, rig)
    assert live.frames(1.0) == plain
    sent = json.loads(live.event(1.0, plain[0]))["home"]
    assert set(sent) == {"hue1", "hue2", "hexa"} and all(isinstance(v, int) and 0 <= v <= 255 for c in sent.values() for v in c)
    assert "home" not in json.loads(live.event(1.0, None))
