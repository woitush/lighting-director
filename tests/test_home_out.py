"""Hue, Hexa and Glide in the show, against stand-ins: no bridge, no lamp and no home network is touched here."""
from contextlib import contextmanager
import io
import json
import os
import socket
import threading
import time

import pytest

from conftest import MOVE
from lightshow.effects import HEADS, PARS, FixtureState
from lightshow.govee import Govee
from lightshow.home import HomeLights
from lightshow.home_out import ZONE, GoveeWalls, HomeOut, HueSpots
from lightshow.live import Live, let_go
from lightshow.rig import Rig
from lightshow.show import load_show

SPOTS = [{"key": f"hue_{n}", "name": f"Spot {n}", "kind": "spot", "pos": [n, 1, 2.5]} for n in (1, 2)]
WALLS = [{"key": "hexa", "name": "Hexa", "kind": "hexa", "pos": [1, 4, 1.6], "govee": "H6061"},
         {"key": "glide", "name": "Glide", "kind": "glide", "pos": [3, 4, 1.6], "govee": "H6062"}]


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


def until(what, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


class Bridge:
    """The Hue bridge's memory; `stream` is used in place of HueStream."""

    def __init__(self):
        def light(n, name, on):
            return {"id": f"l{n}", "owner": {"rid": f"d{n}"}, "metadata": {"name": name}, "on": {"on": on}, "dimming": {"brightness": 40.0},
                    "color": {"xy": {"x": 0.3, "y": 0.3}}, "color_temperature": {"mirek": 222, "mirek_valid": True}}
        self.light = [light(1, "Spot 1", True), light(2, "Spot 2", False), light(3, "Kuchnia", True)]
        self.entertainment = [{"id": f"e{n}", "owner": {"rid": f"d{n}"}} for n in (1, 2, 3)]
        self.entertainment_configuration = [
            {"id": "z1", "metadata": {"name": ZONE}, "status": "inactive", "channels": [{"channel_id": c, "members": [{"service": {"rid": e}}]} for c, e in ((0, "e2"), (1, "e1"))]},
            {"id": "z2", "metadata": {"name": "Inna"}, "status": "inactive", "channels": []}]
        self.sent, self.orders, self.opened, self.closed, self.broken = [], [], [], 0, False
        bridge = self

        class Stream:
            def __init__(self, key, area):
                self.area = area

            @contextmanager
            def _reply(self, data):
                yield io.BytesIO(json.dumps({"data": data}).encode())

            def _ask(self, method, path, body=None):
                what = path.removeprefix("/clip/v2/resource/")
                if method == "GET":
                    return self._reply(getattr(bridge, what))
                bridge.orders.append((what, body))
                return io.BytesIO()

            def __enter__(self):
                bridge.opened.append(self.area)
                return self

            def send(self, colours):
                if bridge.broken:
                    bridge.broken = False
                    raise OSError("przerwane")
                bridge.sent.append(colours)

            def __exit__(self, *_):
                bridge.closed += 1
        self.stream = Stream


def test_every_spot_gets_its_own_colour_and_all_go_back():
    bridge, said = Bridge(), []
    spots = HueSpots(SPOTS, {}, said.append, bridge.stream)
    spots.now = {"hue_1": (1, 0, 0), "hue_2": (0, 0, 1)}
    spots.start()
    assert until(lambda: len(bridge.sent) > 3)
    spots.close()
    assert bridge.sent[-1] == {0: (0, 0, 1), 1: (1, 0, 0)}                       # channel 0 is Spot 2 on this bridge
    assert bridge.opened == ["z1"] and bridge.closed == 1
    warm = {"on": {"on": True}, "dimming": {"brightness": 40.0}, "color_temperature": {"mirek": 222}}
    assert bridge.orders == [("light/l1", warm), ("light/l2", warm), ("light/l2", {"on": {"on": False}})]     # never the kitchen's


@pytest.mark.parametrize("change", ["busy", "foreign", "missing"])
def test_a_zone_that_is_not_ours_alone_is_left_alone(change, monkeypatch):
    bridge, said = Bridge(), []
    if change == "busy":
        bridge.entertainment_configuration[1]["status"] = "active"
    elif change == "foreign":
        bridge.entertainment_configuration[0]["channels"][0]["members"][0]["service"]["rid"] = "e3"
    else:
        del bridge.entertainment_configuration[0]
    spots = HueSpots(SPOTS, {}, said.append, bridge.stream)
    spots.start()
    assert until(lambda: said)
    spots.close()
    assert not bridge.opened and not bridge.orders and len(said) == 1


def test_a_broken_line_comes_back_and_the_first_state_is_the_one_restored(monkeypatch):
    monkeypatch.setattr("lightshow.home_out.RETRY_S", 0.05)
    bridge, said = Bridge(), []
    spots = HueSpots(SPOTS, {}, said.append, bridge.stream)
    spots.start()
    assert until(lambda: bridge.sent)
    bridge.light[0]["dimming"]["brightness"] = 99.0                               # the show's own light by now
    bridge.broken = True
    assert until(lambda: len(bridge.opened) == 2)
    n = len(bridge.sent)
    assert until(lambda: len(bridge.sent) > n)
    spots.close()
    assert bridge.orders[0][1]["dimming"]["brightness"] == 40.0


class Wall:
    """A Govee lamp on this computer's loopback, on ports of its own."""

    def __init__(self, address, model, talk, on=1):
        self.model, self.log = model, []
        self.met: set = set()                                      # who asked "who is there?": the real ones answer nobody else
        self.lit = 0                                               # how many times it went from dark to lit
        self.state = {"onOff": on, "brightness": 14, "color": {"r": 255, "g": 160, "b": 80}, "colorTemInKelvin": 0}
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind((address, talk))
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                raw, who = self.s.recvfrom(4096)
            except OSError:
                return
            m = json.loads(raw)["msg"]
            if m["cmd"] == "devStatus":
                if who not in self.met:
                    continue
                self.s.sendto(json.dumps({"msg": {"cmd": "devStatus", "data": self.state}}).encode(), who)
                continue
            self.log.append((time.monotonic(), m["cmd"], m["data"]))
            was = self.state["onOff"]
            if m["cmd"] == "turn":
                self.state["onOff"] = m["data"]["value"]
            elif m["cmd"] == "brightness":
                self.state["brightness"] = m["data"]["value"]
            else:
                self.state |= m["data"] | {"onOff": 1}             # a colour switches a real one on
            self.lit += self.state["onOff"] > was


@pytest.fixture
def walls():
    base = 24000 + os.getpid() % 5000 * 3                          # two test runs at once must not share them
    talk, hear, ask = base + 2, base + 1, base
    lamps = [Wall("127.0.0.2", "H6061", talk), Wall("127.0.0.3", "H6062", talk, on=0)]
    scan = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    scan.bind(("127.0.0.1", ask))

    def answer():
        while True:
            try:
                _, who = scan.recvfrom(4096)
            except OSError:
                return
            for lamp in lamps:
                lamp.met.add(who)
                lamp.s.sendto(json.dumps({"msg": {"cmd": "scan", "data": {"sku": lamp.model}}}).encode(), who)
    threading.Thread(target=answer, daemon=True).start()
    yield lamps, lambda: Govee("127.0.0.1", ask=("127.0.0.1", ask), hear=hear, talk=talk)
    for s in (scan, *(l.s for l in lamps)):
        s.close()


def test_the_wall_lamps_follow_and_go_back(walls):
    (hexa, glide), connect = walls
    before = [json.loads(json.dumps(l.state)) for l in (hexa, glide)]
    said = []
    part = GoveeWalls(WALLS, said.append, connect)
    part.now = {"hexa": (1, 0, 0), "glide": (0, 0.5, 0)}
    part.start()
    assert until(lambda: glide.state["color"] == {"r": 0, "g": 128, "b": 0} and hexa.state["color"] == {"r": 255, "g": 0, "b": 0})
    assert glide.state["onOff"] == 1 and glide.state["brightness"] == 100
    n = len(hexa.log)
    time.sleep(0.5)
    assert len(hexa.log) == n                                                     # a steady colour is not repeated all the time
    for k in range(60):
        part.now = {"hexa": (k % 2, 0, 1), "glide": (0, 0.5, 0)}
        time.sleep(0.01)
    assert len(hexa.log) - n <= 9                                                 # 10 a second at most
    part.close()
    assert [hexa.state, glide.state] == before


def test_a_lamp_whose_state_is_unknown_is_never_touched(walls, monkeypatch):
    (hexa, glide), connect = walls
    real = Govee.status
    monkeypatch.setattr(Govee, "status", lambda self, address, **k: None if address == "127.0.0.2" else real(self, address, **k))
    said = []
    part = GoveeWalls(WALLS, said.append, connect)
    part.now = {"hexa": (1, 0, 0), "glide": (1, 0, 0)}
    part.start()
    assert until(lambda: glide.log)
    part.close()
    assert not hexa.log and any("Hexa" in s for s in said)


def frame(rig, level=1.0, color=(1.0, 0.0, 0.0)):
    out = {k: FixtureState() for k in rig.fixtures}
    for k in (*PARS, *HEADS):
        out[k] = FixtureState(intensity=level, color=color)
    return out


def test_quick_lamps_keep_the_beat_and_melt_a_fast_series(rig):
    lamps = [SPOTS[0] | {"quick": True}, SPOTS[1]]

    def swing(hz):
        home, seen = HomeLights(lamps, rig), []
        for n in range(240):
            now = home.step(frame(rig, 1.0 if (n / 40 * hz) % 1 < 0.5 else 0.0), n / 40)
            seen.append((now["hue_1"][0], now["hue_2"][0]))
        quick, slow = zip(*seen[120:])
        return max(quick) - min(quick), max(slow) - min(slow)
    beat, fast = swing(2.1), swing(10)
    assert beat[0] > 0.3 > beat[1]                                                # 128 BPM: the spots pulse, a slow lamp hardly
    assert fast[0] < 0.2                                                          # ten flashes a second reach them almost steady


def test_what_it_shines_on_counts_not_where_it_hangs(rig):
    picture = frame(rig, 0.0)
    picture["head_1"] = FixtureState(intensity=1.0, color=(0.0, 0.0, 1.0))        # over the desk
    here, there = SPOTS[0] | {"lights": [0.2, 0.4]}, SPOTS[1] | {"lights": [6.5, 4.1]}
    got = HomeLights([here, there], rig).target(picture)
    assert got["hue_1"][2] > 5 * got["hue_2"][2]


def test_the_show_feeds_them_every_frame_and_the_operators_strobe_does_not(rig):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    live.home = HomeLights([SPOTS[0] | {"quick": True}], rig)
    assert live.home_out is None
    part = type("Part", (), {"now": None})()
    live.home_out = HomeOut([part])
    live.transport.set(60.0, True, 0.0)
    for n in range(80):
        live.frames(n / 40)
    calm = part.now
    assert set(calm) == {"hue_1"}
    assert live.op.press("strobe", 2.0) is None
    seen = set()
    for n in range(20):
        live.frames(2.0 + n / 40)
        seen.add(part.now["hue_1"])
    assert len(seen) == 1


def test_letting_go_waits_for_all_of_them_at_once():
    log = []

    class Part:
        def __init__(self, name): self.name = name
        def close(self): time.sleep(0.3); log.append(self.name)
    live = type("L", (), {"home_out": Part("domowe"), "ha": Part("ha")})()
    t = time.monotonic()
    let_go(live)
    assert sorted(log) == ["domowe", "ha"] and time.monotonic() - t < 0.55
    let_go(type("L", (), {"home_out": None, "ha": None})())


def test_a_wall_lamp_takes_a_colour_for_every_piece_and_comes_back_whole(walls):
    import base64
    (hexa, _), connect = walls
    before = json.loads(json.dumps(hexa.state))
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.now = {"hexa": [(1.0, 0.0, 0.0), (0.0, 0.0, 1.0)], "glide": (0, 0, 0)}
    part.start()

    def packets():
        return [base64.b64decode(d["pt"]) for _, cmd, d in list(hexa.log) if cmd == "razer"]
    assert until(lambda: len(packets()) >= 2)
    assert packets()[0] == bytes.fromhex("bb0001b1010a")                   # the known "on" order
    colours = packets()[1]
    assert colours[:-1] == bytes([0xBB, 0, 8, 0xB0, 1, 2, 255, 0, 0, 0, 0, 255])
    check = 0
    for byte in colours[:-1]:
        check ^= byte
    assert colours[-1] == check
    part.now = {"hexa": (0, 1, 0), "glide": (0, 0, 0)}
    assert until(lambda: hexa.state["color"] == {"r": 0, "g": 255, "b": 0})
    assert packets()[-1] == bytes.fromhex("bb0001b1000b")
    part.close()
    assert {k: hexa.state[k] for k in before} == before


# ---- looked through again
def test_only_the_zones_spots_go_back_and_one_that_refuses_does_not_hold_up_the_others(tmp_path):
    from lightshow.afterwards import Keep
    bridge = Bridge()
    twin = json.loads(json.dumps(bridge.light[2]))
    twin["metadata"]["name"] = "Spot 1"                                           # a lamp of the same name in another room
    bridge.light = [twin, *bridge.light[:2]]
    spots = HueSpots(SPOTS, {}, lambda _: None, bridge.stream)
    spots.keep = Keep(tmp_path / "przed.json")
    spots.start()
    assert until(lambda: bridge.sent)
    assert set(spots.keep.read()["Spoty Hue"]["was"]) == {"l1", "l2"}
    real = bridge.stream._ask

    def refuses(self, method, path, body=None):
        if path.endswith("light/l1"):
            raise OSError("odmowa")
        return real(self, method, path, body)
    bridge.stream._ask = refuses
    spots.close()
    assert {what for what, _ in bridge.orders} == {"light/l2"}
    assert set(spots.keep.read()["Spoty Hue"]["was"]) == {"l1"}                   # the helper tries that one again


def test_the_helper_ends_the_bridges_fast_mode_before_it_puts_the_spots_back():
    bridge = Bridge()
    bridge.entertainment_configuration[0]["status"] = "active"                    # the cut-off program's
    HueSpots(SPOTS, {}, lambda _: None, bridge.stream).back({"l1": {"on": True, "brightness": 40.0, "colour": {}}})
    assert [what for what, _ in bridge.orders] == ["entertainment_configuration/z1", "light/l1"]
    assert bridge.orders[0][1] == {"action": "stop"}


def test_an_answer_cut_in_half_does_not_end_the_spots_for_the_evening(monkeypatch):
    from http.client import IncompleteRead
    monkeypatch.setattr("lightshow.home_out.RETRY_S", 0.05)
    bridge = Bridge()
    spots, real, cut = HueSpots(SPOTS, {}, lambda _: None, bridge.stream), HueSpots._get, []

    def get(self, what):
        if not cut:
            cut.append(1)
            raise IncompleteRead(b"")
        return real(self, what)
    monkeypatch.setattr(HueSpots, "_get", get)
    spots.start()
    assert until(lambda: bridge.sent)
    spots.close()


@pytest.mark.parametrize("held", ["the owner's strobe", "the show's strobe", "nothing"])
def test_a_blackout_darkens_the_home_lamps_too(rig, held):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    live.home = HomeLights([SPOTS[0] | {"quick": True}, SPOTS[1]], rig)
    seen = []
    live.ha = type("Strips", (), {"see": lambda self, state, now, own: seen.append(own), "look": lambda self, frame: seen.append(frame and frame(0.6)[2])})()
    if held == "the show's strobe":
        def shown(*_, **__):
            out = frame(rig)
            for key in (*PARS, *HEADS):
                out[key].strobe_hz = 8.0
            return out
        live._layers = lambda base, bar, beat, now, mixed, real=live._layers: real(shown(), bar, beat, now, mixed)
    live.transport.set(60.0, True, 0.0)
    for n in range(40):
        live.frames(n / 40)
    live.home.now = dict.fromkeys(live.home.now, (0.5, 0.5, 0.5))
    if held == "the owner's strobe":
        assert live.op.press("strobe", 1.0) is None
    assert live.op.press("blackout", 1.0) is None
    seen.clear()
    for n in range(20):
        live.frames(1.0 + n / 40)
    assert max(live.home.now["hue_1"]) < 0.01 and max(live.home.now["hue_2"]) < 0.3      # a slow lamp needs its time
    assert len(seen) > 20 and all(own == {"hue_1": (0.0, 0.0, 0.0), "hue_2": (0.0, 0.0, 0.0)} for own in seen)     # the strips' colours, now and ahead


# ---- giving the wall lamps back: without blinking
def test_a_lamp_that_was_off_goes_dark_once_and_never_blinks(walls):
    (hexa, glide), connect = walls
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.now = {"hexa": (1, 0, 0), "glide": (0, 0.5, 0)}
    part.start()
    assert until(lambda: glide.state["color"]["g"] == 128)
    lit = glide.lit
    part.close()
    assert glide.lit == lit and glide.state == {"onOff": 0, "brightness": 14, "color": {"r": 255, "g": 160, "b": 80}, "colorTemInKelvin": 0}


def test_the_helper_hears_the_lamps_and_leaves_alone_what_is_already_back(walls):
    (hexa, glide), connect = walls
    was = {address: json.loads(json.dumps(lamp.state)) for address, lamp in (("127.0.0.2", hexa), ("127.0.0.3", glide))}
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.back(was)                                                                # a new connection: nobody asked "who is there?" on it yet
    assert not hexa.log and not glide.log


def test_a_silent_lamp_that_was_off_is_only_told_to_go_dark(walls, monkeypatch):
    (hexa, glide), connect = walls
    was = json.loads(json.dumps(glide.state))
    glide.state |= {"onOff": 1, "brightness": 100}
    monkeypatch.setattr(Govee, "status", lambda self, address, **k: None)
    part = GoveeWalls(WALLS, lambda _: None, connect)
    for _ in range(3):
        with pytest.raises(OSError):
            part.back({"127.0.0.3": was})
        part._line = None
    assert until(lambda: glide.state["onOff"] == 0)
    assert glide.lit == 0 and {cmd for _, cmd, _ in glide.log} == {"turn"}


def test_a_lamp_still_lit_after_the_order_to_go_dark_is_not_called_given_back(walls, monkeypatch):
    (hexa, glide), connect = walls
    was = json.loads(json.dumps(glide.state))
    glide.state["onOff"] = 1
    monkeypatch.setattr(Govee, "turn", lambda self, address, on: None)            # the packets get lost
    part = GoveeWalls(WALLS, lambda _: None, connect)
    with pytest.raises(OSError):
        part.back({"127.0.0.3": was})
