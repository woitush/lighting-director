import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.live import Live, make_live_server
from lightshow.looks_bank2 import bank2
from lightshow.rig import Rig
from lightshow.show import load_show

BANK = {"1": [None] * 32, "2": bank2(), "3": [None] * 32, "4": [None] * 32}
PINK_TEAL = 2                      # bank 2, third pad


@pytest.fixture
def live():
    rig = Rig.load()
    lv = Live(load_show(MOVE), rig, rig.cal, code="4321", bank=BANK)
    lv.transport.set(lv.show.grid.seconds_at(41.5), False, now=0.0)    # a lit moment of the show
    return lv


def rgb(live, frame, key):
    return tuple(frame[live.rig.address(key, c) - 1] for c in ("red", "green", "blue"))


def test_colour_look_reaches_the_frame(live):
    before, _ = live.frames(0.0)
    live.looks.toggle("2", PINK_TEAL, now=0.0)
    after, _ = live.frames(0.0)
    assert rgb(live, after, "par_rgb_a") != rgb(live, before, "par_rgb_a")
    assert rgb(live, after, "par_rgb_a") == (255, 33, 140)
    assert after[live.rig.address("par_rgb_a", "intensity") - 1] == before[live.rig.address("par_rgb_a", "intensity") - 1]


def test_operator_blackout_beats_looks(live):
    live.looks.toggle("2", 24, now=0.0)                                # DJ Booth Spot
    live.op.press("blackout", 0.0)
    sim, _ = live.frames(0.1)
    assert sim[live.rig.address("head_1", "dimmer") - 1] == 0


def test_backdrop_lights_pars_and_heads_when_on(live):
    live.transport.set(0.0, False, now=0.0)                            # before the music: dark
    dark, _ = live.frames(0.0)
    assert dark[live.rig.address("par_rgb_a", "intensity") - 1] == 0
    live.set_backdrop(True)
    lit, _ = live.frames(0.0)
    assert lit[live.rig.address("par_rgb_a", "intensity") - 1] > 100
    assert lit[live.rig.address("head_1", "dimmer") - 1] > 100
    live.set_backdrop(False)
    assert live.frames(0.0)[0] == dark


def test_event_lists_active_looks(live):
    live.looks.toggle("2", PINK_TEAL, now=0.0)
    event = json.loads(live.event(0.0, None))
    assert event["looks"]["active"][0]["name"] == "Pink Teal Split" and event["backdrop"] is False


def test_looks_over_http(live):
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    try:
        bank = json.loads(urllib.request.urlopen(base + "/looks/bank").read())
        assert bank["banks"]["2"][0]["name"] == "Ice Blue"
        assert post("/looks/toggle", {"bank": "2", "slot": PINK_TEAL})["ok"]
        assert post("/looks/press", {"bank": "2", "slot": 16})["ok"]           # COB A Hit
        assert post("/looks/keepalive", {"bank": "2", "slot": 16})["ok"]
        assert post("/looks/release", {"bank": "2", "slot": 16})["ok"]
        assert post("/looks/hide", {"bank": "2", "slot": PINK_TEAL, "hidden": True})["ok"]
        assert post("/bank/backdrop", {"on": True})["ok"] and live.backdrop
        for bad in ({"bank": "2", "slot": 99}, {"bank": "7", "slot": 0}, {"bank": "2", "slot": "x"},
                    {"bank": "1", "slot": 0}, {"bank": "2", "slot": 20}):        # out of range, empty, disabled gobo
            with pytest.raises(urllib.error.HTTPError) as error:
                post("/looks/toggle", bad)
            assert error.value.code == 400
        assert post("/looks/clear", {})["ok"] and live.looks.status(0.0)["active"] == []
    finally:
        live.stop()
        server.shutdown()
