"""Laser keys (B green, N RGB): held, on their own lane, shown in the simulator; the real lasers stay dark until a
setting is approved at the lamps (laser_looks)."""
import copy
import json
import threading
import urllib.request

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import ACTIONS, Editor, EditorError
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.rig import Rig
from lightshow.show import LASER_MAX_BARS, Item, Show, load_show, validate
from lightshow.vdj_db import Track
from lightshow.vdj_follow import Follower

PATH = r"H:\Pietro - NOKTURN (Extended).mp3"
GRID = Grid(bpm=128.0, first_beat=0.0)
ADDRESSES = {"laser_green": range(160, 168), "laser_rgb": range(170, 182)}      # 0-based DMX places
KEYS = {"b": "laser_green", "n": "laser_rgb"}


class Clock:
    now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def live(tmp_path):
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, copy.deepcopy(rig.cal), code="1234", clock=Clock(), autoloops=autoloop_bank())
    live.cal["lasers"] = {"approved": []}
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(107), [(GRID.seconds_at(49), GRID.seconds_at(65))], PATH)}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.follower, live.source = Follower(live.show.track["path"]), "vdj"
    return live


def desk(live, bar=40.0):
    live.set_desk(PATH, GRID.seconds_at(bar), False, live.clock())


def lit(dmx):
    return {key for key, places in ADDRESSES.items() if any(dmx[p] for p in places)}


def lasers(live):
    return [i for i in live.editor().show(PATH).items if i.effect == "laser" and i.layer == "reczne"]


@pytest.mark.parametrize("key", KEYS)
def test_a_held_key_lights_its_laser_in_the_simulator_and_never_the_real_one(live, key):
    desk(live)
    live.audition_key(PATH, key, True, live.clock())
    sim, lamps = live.frames(live.clock())
    assert lit(sim) == {KEYS[key]} and lit(lamps) == set()
    live.audition_key(PATH, key, False, live.clock())
    assert lit(live.frames(live.clock())[0]) == set()


def test_a_key_held_too_long_goes_out_by_itself(live):
    desk(live)
    live.audition_key(PATH, "b", True, live.clock())
    for after, on in ((0.9, True), (1.1, False)):
        live.clock.now = 1000.0 + after * LASER_MAX_BARS * GRID.seconds_per_bar
        desk(live)
        assert (lit(live.frames(live.clock())[0]) == {"laser_green"}) is on


def test_blackout_puts_the_laser_out(live):
    desk(live)
    for key in ("b", "v"):
        live.audition_key(PATH, key, True, live.clock())
    assert lit(live.frames(live.clock())[0]) == set()


def test_master_at_zero_puts_the_laser_out(live):
    desk(live)
    live.audition_key(PATH, "b", True, live.clock())
    live.op.set(master=0.5)
    assert lit(live.frames(live.clock())[0]) == {"laser_green"}    # a laser cannot be dimmed: on or off
    live.op.set(master=0.0)
    assert lit(live.frames(live.clock())[0]) == set()


def test_the_preview_setting_stays_out_of_the_lamps_calibration(live):
    assert live.cal["lasers"]["approved"] == []
    assert {e["laser"] for e in live.sim_cal["lasers"]["approved"]} == set(ADDRESSES)


def test_an_approved_setting_is_used_as_it_is_in_the_simulator_too(live):
    mine = {"laser": "laser_green", "channels": {"1": 200, "2": 7}}
    cal = copy.deepcopy(live.cal) | {"lasers": {"approved": [mine]}}
    other = Live(load_show(MOVE), live.rig, cal, code="1", clock=Clock())
    assert [e for e in other.sim_cal["lasers"]["approved"] if e["laser"] == "laser_green"] == [mine]


@pytest.mark.parametrize("key", KEYS)
def test_recorded_on_its_own_lane_as_long_as_held(live, key):
    ed = live.editor()
    ed.press(PATH, key, 40, True, "Laser")
    ed.press(PATH, key, 41, False, "Laser")
    (item,) = lasers(live)
    assert (item.start_bar, item.end_bar, item.layer) == (40, 41, "reczne")
    assert item.params["laser"] == KEYS[key] and item.params["lane"] == "Laser"
    assert next(i for i in ed.state(PATH)["items"] if i["effect"] == "laser" and i["layer"] == "reczne")["lamps"] == [KEYS[key]]


def test_a_recorded_key_never_released_ends_at_the_limit(live):
    ed = live.editor()
    ed.press(PATH, "b", 40, True, "Laser")
    assert lasers(live)[0].end_bar == 40 + LASER_MAX_BARS
    ed.press(PATH, "b", 50, False, "Laser")
    assert lasers(live)[0].end_bar == 40 + LASER_MAX_BARS


def test_a_block_cannot_be_pulled_past_the_limit(live):
    ed = live.editor()
    ed.press(PATH, "n", 40, True, "Laser")
    ed.press(PATH, "n", 41, False, "Laser")
    index = next(n for n, i in enumerate(ed.show(PATH).items) if i.effect == "laser" and i.layer == "reczne")
    ed.move_item(PATH, index, 44, 44 + LASER_MAX_BARS)
    with pytest.raises(EditorError, match="limit"):
        ed.move_item(PATH, index, 44, 44.25 + LASER_MAX_BARS)
    assert (lasers(live)[0].start_bar, lasers(live)[0].end_bar) == (44, 44 + LASER_MAX_BARS)


def test_the_lane_is_added_to_an_older_show_above_brightness(live):
    ed = live.editor()
    show = ed.show(PATH)
    show.track["lanes"] = [l for l in show.track["lanes"] if l["group"] != "lasers"]
    names = [l["name"] for l in ed.show(PATH).track["lanes"]]
    assert names[-2:] == ["Laser", "Jasność"]


def test_a_muted_lane_keeps_the_laser_dark(live):
    ed = live.editor()
    ed.press(PATH, "b", 40, True, "Laser")
    ed.press(PATH, "b", 41, False, "Laser")
    at = lambda: render(ed.show(PATH), live.rig, GRID.seconds_at(40.5))["laser_green"].intensity
    assert at() > 0
    ed.set_lanes(PATH, {"Laser": {"mute": True}})
    assert at() == 0


def test_the_page_is_told_which_lasers_are_blocked_on_the_lamps(live):
    assert live.editor().state(PATH)["lasers_blocked"] == ["laser_green", "laser_rgb"]
    live.cal["lasers"]["approved"] = [{"laser": "laser_green", "channels": {"1": 200}}]
    assert live.editor().state(PATH)["lasers_blocked"] == ["laser_rgb"]


def test_validate_refuses_a_long_laser(live):
    show = Show({"path": PATH}, GRID, [Item("reczne", "laser", 1, 1.5 + LASER_MAX_BARS, {"laser": "laser_rgb"})])
    assert any("laser" in e and "limit" in e for e in validate(show, live.rig))


def test_the_pages_are_told_which_lasers_may_light_on_the_lamps(live):
    def told():
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/live/info") as answer:
            return json.loads(answer.read())["lasers_approved"]

    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        assert told() == []         # the simulator's own preview setting does not count
        live.cal["lasers"]["approved"] = [{"laser": "laser_green", "channels": {"1": 200}}]
        assert told() == ["laser_green"]
    finally:
        server.shutdown()
        server.server_close()
