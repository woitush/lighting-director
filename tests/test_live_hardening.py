"""Findings from the live-mode review, each pinned by a test."""
import http.client
import json
import threading
import time

import pytest

from conftest import MOVE
from lightshow.effects import FixtureState
from lightshow.live import Live, make_live_server
from lightshow.operator import Operator, apply_operator
from lightshow.rig import Rig
from lightshow.show import load_show

BAR = 240 / 140


@pytest.fixture
def live():
    rig = Rig.load()
    return Live(load_show(MOVE), rig, rig.cal, code="4321")


@pytest.fixture
def server(live):
    srv = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    live.stop()
    srv.shutdown()


def request(srv, method, path, body=None, headers=None, raw=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    conn.request(method, path, body=data, headers={"Content-Type": "application/json", **(headers or {})})
    resp = conn.getresponse()
    out = resp.status, resp.read(), resp.getheader("Set-Cookie")
    conn.close()
    return out


# ---- ticker failure (review I2) ----
class FailingLamps:
    def __init__(self):
        self.sent = []

    def send(self, frame, at=None):
        self.sent.append(frame)
        if len(self.sent) >= 3:
            raise RuntimeError("WinUsb_WritePipe failed")


def test_ticker_error_blacks_out_and_reports(live):
    lamps, fatal = FailingLamps(), []
    live.start(lamps, on_fatal=fatal.append)
    deadline = time.time() + 3
    while not fatal and time.time() < deadline:
        time.sleep(0.02)
    assert fatal and "WinUsb" in fatal[0]
    assert lamps.sent[-1] == bytes(512)          # tried to black out after the error
    assert not live.running


# ---- access from the LAN (review I3, M7, M9) ----
def test_lan_client_needs_code(live, server):
    live.local_addresses = ()                    # treat this test client as a LAN device
    status, body, _ = request(server, "GET", "/live/info")
    assert status == 200 and "code" not in json.loads(body)
    assert request(server, "POST", "/panel/press", {"name": "flash"})[0] == 403
    assert request(server, "POST", "/live/transport", {"t": 1, "playing": True})[0] == 403
    assert request(server, "GET", "/live/stream")[0] == 403
    status, _, cookie = request(server, "POST", "/panel/login", {"code": "4321"})
    assert status == 200
    token = cookie.split(";")[0]
    assert request(server, "POST", "/panel/press", {"name": "flash"}, {"Cookie": token})[0] == 200
    assert request(server, "POST", "/live/transport", {"t": 1}, {"Cookie": token})[0] == 403


def test_foreign_origin_and_host_rejected(server):
    assert request(server, "POST", "/panel/press", {"name": "flash"}, {"Origin": "http://evil.example"})[0] == 403
    assert request(server, "POST", "/panel/press", {"name": "flash"}, {"Host": "evil.example:8765"})[0] == 403
    port = server.server_address[1]
    assert request(server, "POST", "/panel/press", {"name": "flash"}, {"Origin": f"http://127.0.0.1:{port}"})[0] == 200


def test_a_refusal_always_arrives_even_when_the_body_was_not_read(server):
    big = b'{"name": "' + b"x" * 30_000 + b'"}'
    for _ in range(60):
        assert request(server, "POST", "/panel/press", raw=big, headers={"Origin": "http://evil.example"})[0] == 403


def test_lockout_is_per_device(live):
    for _ in range(5):
        live.login("1111", now=1.0, ip="192.168.0.66")
    assert live.login("4321", now=2.0, ip="192.168.0.66") is None
    assert live.login("4321", now=2.0, ip="192.168.0.20") is not None


# ---- show data paths (review M4) ----
@pytest.mark.parametrize("path", ["/Data/move/meta.json", "/%64ata/move/meta.json", "/DATA/", "/data/move/rig.json"])
def test_exported_data_not_served_in_live_mode(server, path):
    assert request(server, "GET", path)[0] == 404


# ---- input checks (review M8, M10) ----
def test_transport_rejects_non_finite(server):
    assert request(server, "POST", "/live/transport", raw=b'{"t": NaN, "playing": true}')[0] == 400
    assert request(server, "POST", "/live/transport", raw=b'{"t": 1e999, "playing": true}')[0] == 400


def test_transport_stops_extrapolating_without_reports(live):
    live.transport.set(10.0, True, now=0.0)
    assert live.transport.position(2.0) == pytest.approx(12.0)
    assert live.transport.position(60.0) == pytest.approx(13.0)


def test_bad_bodies(server):
    assert request(server, "POST", "/panel/press", raw=b"[1,2]")[0] == 400
    assert request(server, "POST", "/panel/login", {"code": "żółć"})[0] == 403
    assert request(server, "POST", "/panel/press", raw=b"{}", headers={"Content-Length": "-5"})[0] == 400


def test_status_stream_is_light(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
    conn.request("GET", "/live/stream?status=1")
    resp = conn.getresponse()
    line = b""
    while not line.startswith(b"data:"):
        line = resp.fp.readline()
    conn.close()
    event = json.loads(line[5:])
    assert "dmx" not in event and "status" in event


# ---- operator respects the show (review M5, M6) ----
def frame(rig, level):
    return {k: FixtureState(intensity=level if rig.fixtures[k].kind not in ("fog", "laser") else 0.0)
            for k in rig.fixtures}


def test_uv_follows_master_and_show_blackout(live):
    rig = live.rig
    op = Operator(BAR)
    op.set(uv=True, master=0.0)
    assert apply_operator(frame(rig, 0.5), op, rig, 0.0)["par_rgbwauv_1"].uv == 0.0
    op.set(master=1.0)
    assert apply_operator(frame(rig, 0.5), op, rig, 0.0)["par_rgbwauv_1"].uv == 1.0
    assert apply_operator(frame(rig, 0.0), op, rig, 0.0)["par_rgbwauv_1"].uv == 0.0


def test_heads_target_does_not_break_show_blackout(live):
    rig = live.rig
    op = Operator(BAR)
    op.set(heads="console")
    assert apply_operator(frame(rig, 0.0), op, rig, 0.0)["head_1"].intensity == 0.0
    assert apply_operator(frame(rig, 0.3), op, rig, 0.0)["head_1"].intensity >= 0.7


def test_a_page_that_asks_for_all_its_files_at_once_gets_every_one(live):
    """A browser opens a page of thirty files with many connections in one moment; none may be turned away."""
    import socket
    srv = make_live_server(live, host="127.0.0.1", port=0)          # nobody answers yet: they all have to wait in the queue
    waiting = []
    try:
        for _ in range(40):
            s = socket.socket()
            s.settimeout(1.0)
            waiting.append(s)
            s.connect(srv.server_address)
    finally:
        for s in waiting:
            s.close()
        live.stop()
        srv.server_close()
    assert len(waiting) == 40
