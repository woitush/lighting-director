"""The stage lamps' line comes back by itself, and VirtualDJ's silence does not freeze the lights."""
import json
import threading
import time

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.live import Live, lights_out
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.stage_line import StageLine
from lightshow.vdj_follow import Follower

LIT = bytes([9]) * 512


def until(what, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


class Interface:
    """A pretend USB interface that can be pulled out."""
    def __init__(self):
        self.there, self.sent, self.opened, self.closed, self.busy = True, [], 0, 0, False

    def __call__(self):
        return self

    def __enter__(self):
        if self.busy:
            raise RuntimeError("SoundSwitch is running; close it first")
        if not self.there:
            raise RuntimeError("CreateFile failed: Windows error 2")
        self.opened += 1
        return self

    def __exit__(self, *_):
        self.closed += 1
        if not self.there:
            raise RuntimeError("WinUsb_WritePipe failed")
        self.sent.append(bytes(512))

    def send(self, frame):
        if not self.there:
            raise RuntimeError("WinUsb_WritePipe failed")
        self.sent.append(frame)


@pytest.fixture
def usb():
    usb, said = Interface(), []
    line = StageLine(usb, said.append, retry_s=0.05)
    usb.line, usb.said = line, said
    yield usb
    line.close()


def test_a_pulled_cable_is_told_and_the_light_comes_back(usb):
    usb.line.start()
    assert until(lambda: usb.line.working)
    usb.line.send(LIT)
    assert until(lambda: usb.sent[-1:] == [LIT])
    usb.there = False
    assert until(lambda: not usb.line.working) and "kabel USB" in usb.line.why
    for _ in range(20):
        usb.line.send(LIT)                         # the show goes on, nothing fails
        time.sleep(0.01)
    usb.sent.clear()
    usb.there = True
    assert until(lambda: usb.line.working and LIT in usb.sent or usb.line.send(LIT))
    assert usb.opened == 2 and sum("kabel" in s for s in usb.said) == 1          # told once, not every try


def test_soundswitch_holding_the_interface_is_named(usb):
    usb.busy = True
    usb.line.start()
    assert until(lambda: "SoundSwitch" in usb.line.why)
    usb.busy = False
    assert until(lambda: usb.line.working)


def test_a_hung_loop_ends_in_darkness_not_in_a_frozen_frame(usb):
    now = [0.0]
    usb.line._clock = lambda: now[0]
    usb.line.start()
    usb.line.send(LIT)
    assert until(lambda: LIT in usb.sent)
    now[0] = 1.5
    assert until(lambda: usb.sent[-1] == bytes(512))


def test_closing_leaves_the_stage_dark(usb):
    usb.line.start()
    usb.line.send(LIT)
    assert until(lambda: LIT in usb.sent)
    usb.line.close()
    assert usb.sent[-1] == bytes(512) and usb.closed == 1 and not usb.line.working


# ---- VirtualDJ goes silent
@pytest.fixture
def live():
    rig = Rig.load()
    clock = [100.0]
    lv = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank(), clock=lambda: clock[0])
    lv.now = clock
    lv.follower, lv.source = Follower(lv.show.track["path"]), "vdj"
    lv.follower.path = lv.show.track["path"]
    lv.transport.set(lv.show.grid.seconds_at(41.0), True, now=100.0)
    return lv


def at(live, now):
    live.now[0] = now
    return live.frames(now)[0], json.loads(live.event(now, None))


def test_silence_brings_the_autoloops_in_the_same_tempo_and_says_so(live):
    _, before = at(live, 102.0)
    assert not before["silent"] and not before["autoloop"]["on"] and before["note"] is None
    one, event = at(live, 104.0)
    assert event["silent"] and event["autoloop"]["on"] and "zamilkł" in event["note"]
    assert event["bar"] == pytest.approx(live.show.grid.bar_at(live.show.grid.seconds_at(41.0) + 4.0), abs=0.01)
    assert len({at(live, 104.0 + k * 0.4)[0] for k in range(8)}) > 3                 # the light moves on


def test_the_show_is_back_with_virtualdj(live):
    at(live, 104.0)
    live.transport.set(live.show.grid.seconds_at(44.0), True, now=110.0)
    _, event = at(live, 110.0)
    assert not event["silent"] and not event["autoloop"]["on"] and event["note"] is None


def test_a_pause_is_not_silence(live):
    live.transport.set(50.0, False, now=100.0)
    _, event = at(live, 160.0)
    assert not event["silent"] and not event["autoloop"]["on"] and event["t"] == 50.0


def test_autoloops_picked_before_or_during_the_silence_stay(live):
    live.autoloops.play("upbeat", 0)
    at(live, 104.0)
    live.transport.set(60.0, True, now=110.0)
    assert at(live, 110.0)[1]["autoloop"]["on"]


def test_stopped_by_hand_in_the_silence_the_show_goes_on(live):
    at(live, 104.0)
    live.autoloops.stop()
    live._rescue = False                             # what the page's stop button does
    a, event = at(live, 105.0)
    b, _ = at(live, 106.3)
    assert not event["autoloop"]["on"] and "Pokaz leci dalej" in event["note"] and a != b


def test_a_track_without_a_show_keeps_its_autoloops_after_the_silence(live):
    live.grids = {r"h:\inny.mp3": Grid(bpm=128.0, first_beat=0.5)}
    live.follower.path = r"H:\inny.mp3"
    live.transport.set(10.0, True, now=100.0)
    assert at(live, 100.0)[1]["autoloop"]["on"]
    at(live, 104.0)
    live.transport.set(20.0, True, now=110.0)
    assert at(live, 110.0)[1]["autoloop"]["on"]


# ---- what the page is told
class Part:
    def __init__(self, name, working, joining=False): self.name, self.working, self.joining = name, working, joining
    def close(self): self.closed = True


def test_lines_are_empty_in_the_simulator_and_tell_each_kind_of_lamp(live):
    assert at(live, 100.5)[1]["lines"] == []
    live.lamp_line = Part("scena", False)
    live.lamp_line.why = "sprawdź kabel USB od lamp"
    live.home_out = type("Out", (), {"parts": [Part("Spoty Hue", True), Part("Hexa i Glide", False, True)], "see": lambda self, c: None, "close": lambda self: None})()
    assert live.lines() == [{"name": "Lampy sceny", "ok": False, "why": "sprawdź kabel USB od lamp", "joining": False},
                            {"name": "Spoty Hue", "ok": True, "why": "", "joining": False},
                            {"name": "Hexa i Glide", "ok": False, "why": "", "joining": True}]
    lights_out(live)
    assert live.lamp_line.closed


def test_the_first_moments_are_joining_and_only_a_failure_is_one():
    from lightshow.home_out import GoveeWalls
    gate, done = threading.Event(), threading.Event()

    def nobody():
        gate.wait(5)
        done.set()
        raise OSError("cisza")
    line, wall = StageLine(nobody, say=lambda _: None), GoveeWalls([], lambda _: None, nobody)
    assert line.joining and wall.joining
    line.start(), wall.start()
    time.sleep(0.1)
    assert line.joining and wall.joining and not line.working and not wall.working
    gate.set()
    for _ in range(100):
        if not line.joining and not wall.joining:
            break
        time.sleep(0.02)
    assert not line.joining and not wall.joining and line.why
    line.close(), wall.close()


def test_the_strips_say_why_they_left(live):
    from lightshow.ha import HaLights
    live.ha = HaLights("", "", live.rig, say=lambda _: None, settle_s=0.0)
    assert live.lines() == [{"name": "Listwy", "ok": False, "why": "", "joining": True}]
    live.ha._end("ktoś zgasił światła")
    (row,) = live.lines()
    assert not row["joining"] and row["why"].startswith("ktoś zgasił światła") and "włączeniu programu" in row["why"]
    live.ha = None


@pytest.mark.parametrize("error, said", [
    ("SoundSwitch is running; close it first", "SoundSwitch jest włączony"),
    ("CreateFile failed: Windows error 2 (x)", "kabel USB"),
    ("CreateFile failed: Windows error 5 (x)", "inny program"),
    ("WinUsb_WritePipe failed: Windows error 121 (x)", "wyjmij go z USB"),
    ("WinUsb_Initialize failed: Windows error 1 (x)", "sterownik"),
])
def test_the_reason_is_the_real_one(error, said):
    from lightshow.stage_line import reason
    assert said in reason(RuntimeError(error))
