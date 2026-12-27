import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.autoloops import render_autoloop
from lightshow.autoloops_bank import autoloop_bank
from lightshow.engine import to_dmx
from lightshow.live import Live, make_live_server
from lightshow.rig import Rig
from lightshow.show import load_show


@pytest.fixture
def live():
    rig = Rig.load()
    clock = [100.0]
    lv = Live(load_show(MOVE), rig, rig.cal, code="4321", clock=lambda: clock[0], autoloops=autoloop_bank())
    lv.transport.set(lv.show.grid.seconds_at(41.5), True, now=100.0)
    return lv


def test_autoloop_replaces_the_show_and_stop_restores(live):
    show_frame, _ = live.frames(100.0)
    live.autoloops.play("upbeat", 0)
    sim, _ = live.frames(100.0)
    bar = live.show.grid.bar_at(live.transport.position(100.0))
    loop = autoloop_bank()["upbeat"][0]
    expected = to_dmx(render_autoloop(loop, live.rig, bar, live.transport.position(100.0)), live.rig, live.sim_cal,
                      dict(live.head_ways))
    assert sim == expected and sim != show_frame
    live.autoloops.stop()
    assert live.frames(100.0)[0] == show_frame


def test_event_reports_the_autoloop(live):
    live.autoloops.play("smooth", 2)
    event = json.loads(live.event(100.0, None))
    assert event["autoloop"]["on"] and event["autoloop"]["name"] == "Deep Red Calm"


def test_autoloops_over_http(live):
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    try:
        bank = json.loads(urllib.request.urlopen(base + "/autoloops/bank").read())
        assert bank["banks"]["dynamic"][0]["name"] == "Chase Storm"
        assert post("/autoloops/play", {"bank": "dynamic", "index": 3})["ok"]
        assert live.autoloops.choice == ("dynamic", 3)
        assert post("/autoloops/next")["ok"] and live.autoloops.choice == ("dynamic", 4)
        assert post("/autoloops/prev")["ok"] and live.autoloops.choice == ("dynamic", 3)
        assert post("/autoloops/repeat", {"on": True})["ok"] and live.autoloops.repeat
        assert post("/autoloops/mode", {"mode": "random", "scope": "all"})["ok"]
        assert live.autoloops.mode == "random" and live.autoloops.scope == "all"
        for path, body in (("/autoloops/play", {"bank": "techno", "index": 0}), ("/autoloops/play", {"bank": "dynamic", "index": 9}),
                           ("/autoloops/mode", {"mode": "shuffle"})):
            with pytest.raises(urllib.error.HTTPError) as error:
                post(path, body)
            assert error.value.code == 400
        assert post("/autoloops/stop")["ok"] and not live.autoloops.on
    finally:
        live.stop()
        server.shutdown()
