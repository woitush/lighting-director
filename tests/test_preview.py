import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.live import Live, make_live_server
from lightshow.rig import Rig
from lightshow.show import load_show

SPEC = {"position": "center", "motion": "pan", "cycle": 1, "step": False, "phase": "together", "size": "large"}


@pytest.fixture
def live():
    rig = Rig.load()
    lv = Live(load_show(MOVE), rig, rig.cal, code="4321")
    lv.transport.set(lv.show.grid.seconds_at(41.5), False, now=0.0)
    return lv


def pan(live, frame, head="head_1"):
    return frame[live.rig.address(head, "pan") - 1]


def test_preview_replaces_show_and_off_restores(live):
    show_sim, _ = live.frames(0.0)
    live.set_preview(SPEC, now=0.0)
    sim, _ = live.frames(0.0)
    assert sim != show_sim
    assert sim[live.rig.address("par_rgb_a", "intensity") - 1] == 0
    live.set_preview(None, now=0.0)
    assert live.frames(0.0)[0] == show_sim


def test_preview_moves_without_music(live):
    live.set_preview(SPEC, now=10.0)
    a, _ = live.frames(10.0)
    b, _ = live.frames(10.0 + live.show.grid.seconds_per_bar / 4)       # quarter of the pan cycle later
    assert pan(live, a) != pan(live, b)


def test_event_carries_the_preview_beat(live):
    live.set_preview(SPEC, now=10.0)
    event = json.loads(live.event(10.0 + live.show.grid.seconds_per_bar * 1.5, None))
    assert event["preview_bar"] == pytest.approx(2.5)


def test_operator_blackout_still_wins_over_preview(live):
    live.set_preview(SPEC, now=0.0)
    live.op.press("blackout", 0.0)
    sim, lamps = live.frames(0.1)
    assert sim[live.rig.address("head_1", "dimmer") - 1] == 0


def test_bad_preview_is_rejected(live):
    with pytest.raises(ValueError):
        live.set_preview(SPEC | {"position": "nowhere"}, now=0.0)
    assert live.preview is None


def test_preview_over_http(live):
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(body):
        req = urllib.request.Request(base + "/bank/preview", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    try:
        assert post(SPEC)["ok"] and live.preview["position"] == "center"
        with pytest.raises(urllib.error.HTTPError) as error:
            post(SPEC | {"motion": "dance"})
        assert error.value.code == 400
        assert json.loads(live.event(0.0, None))["preview"]["motion"] == "pan"
        assert post({"off": True})["ok"] and live.preview is None
    finally:
        live.stop()
        server.shutdown()
