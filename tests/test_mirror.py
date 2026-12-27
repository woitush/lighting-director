"""The preview shows what the lamps in the room do, not what the show would like them to do."""
import json

import pytest

from conftest import MOVE
from lightshow.ha import LAMPS, Rehearsal
from lightshow.live import Live
from lightshow.mirror import CLEAR_S, Smoke
from lightshow.rig import Rig
from lightshow.show import load_show
from test_ha import FAST, TOKEN, ALL, fake, frame, ha, play, rig, until          # noqa: F401  its fixtures

STRIPS = {lamp["home"] for lamp in LAMPS.values()}


def test_a_strip_is_shown_only_once_its_order_went_through(ha, fake, rig):
    one = ha()
    one.start()
    assert until(lambda: one.active)
    play(one, frame(rig), 6)
    assert until(lambda: STRIPS <= set(one.shown))
    assert until(lambda: one.shown["podloga"][0] > 0.4 and one.shown["podloga"][2] < 0.01)
    fake.status = 500                                                      # the orders fail: the strips stay as they were
    play(one, frame(rig, (0.0, 0.0, 1.0)), 6, 10)
    import time
    time.sleep(0.4)
    assert one.shown["podloga"][0] > 0.4 and one.shown["podloga"][2] < 0.01


def test_before_the_first_order_a_strip_is_shown_as_home_assistant_has_it(ha, fake, rig):
    fake.states = {"light.przyklad_podloga": {"state": "on", "attributes": {"rgb_color": [255, 0, 0], "brightness": 255}},
                   "light.przyklad_sufit_1": {"state": "off", "attributes": {}}}
    one = ha()
    one.start()
    assert until(lambda: "podloga" in one.shown)
    assert one.shown["podloga"] == pytest.approx((0.7, 0, 0)) and one.shown["listwa_d"] == (0.0, 0.0, 0.0)


def test_without_lamps_the_strips_are_rehearsed_at_their_real_pace(rig):
    one = Rehearsal(rig, lead_s=0.01, pace=0.05)
    one.start()
    try:
        assert until(lambda: one.active)
        play(one, frame(rig), 6)
        assert until(lambda: one.shown.get("podloga", (0, 0, 0))[0] > 0.4)
        play(one, frame(rig, (0.0, 0.0, 1.0)), 6, 10)
        assert one.shown["podloga"][0] > 0.4                               # not at once
        assert until(lambda: one.shown["podloga"][2] > 0.4)
    finally:
        one.close()


@pytest.fixture
def live():
    r = Rig.load()
    return Live(load_show(MOVE), r, r.cal, code="1")


def seen(live, now):
    sim, _ = live.frames(now)
    return json.loads(live.event(now, sim))


def test_the_preview_takes_strips_and_lamps_from_what_was_sent(live):
    class Part:
        name, working, joining, lamps = "Spoty Hue", True, False, [{"key": "hue_1"}, {"key": "hue_2"}]
        shown = {"hue_1": (0.0, 1.0, 0.0)}

        def see(self, *_):
            pass
        parts = property(lambda self: [self])

    class Strips:
        active, rehearsal, joining, why, shown = True, False, False, "", {"podloga": (0.0, 0.0, 1.0)}

        def see(self, *_):
            pass
        look = see
    live.home_out, live.ha = Part(), Strips()
    home = seen(live, 0.0)["home"]
    assert home["hue_1"] == [0, 255, 0] and home["hue_2"] == [0, 0, 0]         # the second one got nothing: dark
    assert home["podloga"] == [0, 0, 255] and home["monitor"] == [0, 0, 0]


def test_a_rehearsal_is_not_a_lamp_line(live):
    class Strips:
        active, rehearsal, shown = True, True, {}
    live.ha = Strips()
    assert live.lines() == []


def test_smoke_fills_the_room_and_takes_minutes_to_go():
    smoke = Smoke()
    assert smoke.step(0.0, 0.0) == 0.0
    for k in range(1, 31):
        level = smoke.step(1.0, k / 10)
    assert level > 0.5
    half = Smoke()
    for k in range(31):
        soft = half.step(0.2, k / 10)
    assert 0.05 < soft < level / 2                                         # a weaker puff, less haze
    later = smoke.step(0.0, 3.0 + CLEAR_S)
    assert later == pytest.approx(level * 0.37, abs=0.02)


def test_with_real_lamps_the_haze_is_the_smoke_that_was_let_out(live):
    assert "haze" not in seen(live, 0.0)                                   # the simulator alone keeps its light haze
    live.smoke = Smoke()
    assert seen(live, 0.0)["haze"] == 0
    live.op.press("fog", 0.1)
    for k in range(1, 20):
        live.op.press("fog", k / 10)
        haze = seen(live, k / 10)["haze"]
    assert haze > 0.2
