import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.live import Live, Transport, make_live_server
from lightshow.rig import Rig
from lightshow.show import load_show


@pytest.fixture
def live():
    rig = Rig.load()
    return Live(load_show(MOVE), rig, rig.cal, code="4321")


def test_transport_runs_only_while_playing():
    tr = Transport()
    tr.set(10.0, True, now=100.0)
    assert tr.position(101.5) == pytest.approx(11.5)
    tr.set(20.0, False, now=102.0)
    assert tr.position(110.0) == pytest.approx(20.0)


def test_operator_blackout_reaches_frame(live):
    live.transport.set(live.show.grid.seconds_at(41.5), False, now=0.0)
    sim, lamps = live.frames(0.0)
    assert sim[30] > 0
    live.op.press("blackout", 0.0)
    sim, lamps = live.frames(0.1)
    assert sim[30] == 0 and lamps[30] == 0


def test_fog_shown_in_simulator_but_blocked_on_unverified_lamp(live):
    live.cal["fog"]["verified"] = False
    live.op.press("fog", 0.0)
    sim, lamps = live.frames(0.1)
    assert sim[190] == 255
    assert lamps[190:197] == bytes(7)


def test_login_with_code_and_lockout(live):
    assert live.login("0000", now=0.0) is None
    token = live.login("4321", now=0.0)
    assert token and live.authorized("192.168.0.20", f"lstoken={token}")
    assert not live.authorized("192.168.0.20", "")
    assert not live.authorized("192.168.0.20", "lstoken=zly")
    assert live.authorized("127.0.0.1", "")
    for _ in range(5):
        live.login("1111", now=1.0)
    assert live.login("4321", now=2.0) is None          # locked
    assert live.login("4321", now=32.0) is not None     # lock over


def test_http_panel_flow(live):
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    try:
        info = json.loads(urllib.request.urlopen(base + "/live/info").read())
        assert info["code"] == "4321" and info["bpm"] == 140
        assert post("/live/transport", {"t": 10.0, "playing": True})["ok"]
        assert post("/panel/press", {"name": "fog"})["ok"]
        assert post("/panel/set", {"palette": "Deep Red", "master": 0.5})["ok"]
        with pytest.raises(urllib.error.HTTPError):
            post("/panel/set", {"palette": "Nope"})
        with urllib.request.urlopen(base + "/live/stream") as stream:
            line = b""
            while not line.startswith(b"data:"):
                line = stream.readline()
        event = json.loads(line[5:])
        assert {"t", "bar", "dmx", "status"} <= event.keys()
        assert event["status"]["palette"] == "Deep Red"
        rig = json.loads(urllib.request.urlopen(base + "/live/rig.json").read())
        assert rig["calibration"]["fog"]["verified"] is True        # simulator view
    finally:
        live.stop()
        server.shutdown()
