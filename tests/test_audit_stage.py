"""What the stage may never do."""
import threading
import time

import pytest

from conftest import MOVE
from lightshow.engine import render
from lightshow.live import Live, lights_out
from lightshow.looks import Deck, validate_look
from lightshow.operator import Operator
from lightshow.rig import Rig
from lightshow.show import Item, load_show
from lightshow.stage_line import StageLine
from lightshow.vdj_follow import Follower, connect
from test_looks import SPB, STROBE, bank_with
from test_stage_line import Interface, until
from test_vdj_follow import send_time, sysex
from test_warden import FPS, GRID, live, longest, mine, play, show  # noqa: F401  (live is a fixture)

GREEN, SMOKE = 160, 190                       # places in the frame of the lamps


def lit(frame):
    return frame[SMOKE] or any(frame[160:168]) or any(frame[170:182])


# ---- 8.1
@pytest.fixture
def followed():
    rig = Rig.load()
    clock = [0.0]
    lv = Live(load_show(MOVE), rig, rig.cal, code="1", clock=lambda: clock[0])
    lv.now = clock
    lv.on = connect(lv, Follower(lv.show.track["path"]))
    return lv


def test_a_lost_track_name_never_lights_a_laser_of_another_show(followed):
    short, name = followed.on
    lasers = [i for i in followed.show.items if i.effect == "laser"]
    assert lasers
    for item in lasers:
        t0 = followed.now[0] + 10
        at = followed.show.grid.seconds_at((item.start_bar + item.end_bar) / 2)
        name(sysex(1, r"C:\Muzyka\inny.mp3"), t0)
        short(0x90, 0x10, 127, t0); short(0x90, 0x11, 127, t0)
        for n in range(4):
            send_time(short, 0x10, at + n * 0.02, t0 + n * 0.02)
        name(sysex(1, ""), t0 + 0.08)
        assert followed.follower.path is None
        for n in range(200):
            followed.now[0] = t0 + 0.1 + n / 40
            send_time(short, 0x10, at + 0.1 + n / 40, followed.now[0])
            assert not lit(followed.frames(followed.now[0])[1])


def test_its_own_track_does_light_it(followed):               # the check above can fail
    short, name = followed.on
    item = next(i for i in followed.show.items if i.effect == "laser")
    at = followed.show.grid.seconds_at((item.start_bar + item.end_bar) / 2)
    name(sysex(1, followed.show.track["path"]), 0.0)
    short(0x90, 0x10, 127, 0.0); short(0x90, 0x11, 127, 0.0)
    for n in range(4):
        send_time(short, 0x10, at + n * 0.02, n * 0.02)
    assert lit(followed.frames(0.07)[1])


def test_faders_alone_do_not_keep_a_dead_deck_alive(followed):
    short, name = followed.on
    name(sysex(1, followed.show.track["path"]), 0.0)
    short(0x90, 0x10, 127, 0.0); short(0x90, 0x11, 127, 0.0)
    for n in range(3):
        send_time(short, 0x10, 60.0 + n * 0.02, n * 0.02)
    for n in range(1, 101):                                   # no time any more, the crossfader still moves
        followed.now[0] = n / 10
        short(0xB0, 0x30, n % 127, followed.now[0])
    assert followed.signal_lost(10.0)
    assert followed._position(10.0) == pytest.approx(70.0, abs=0.1)


@pytest.mark.parametrize("what", ["laser", "fog"])
def test_a_pause_puts_out_smoke_and_lasers(live, what):
    live.show = show(mine(what, 1, 3, **({"laser": "laser_green"} if what == "laser" else {"level": 1.0})))
    assert lit(play(live, 1)[-1])
    live.transport.set(1.0, False, now=1.0)
    assert not any(lit(live.frames(1.0 + n / FPS)[1]) for n in range(200))


def test_a_loop_of_the_music_does_not_make_a_longer_laser(live):
    live.show = show(Item("auto", "laser", 1, 3, {"laser": "laser_green"}))         # the owner's own may
    frames = []
    for n in range(10 * FPS):
        live.transport.set((n / FPS) % 1.0, True, now=n / FPS)
        frames.append(live.frames(n / FPS)[1])
    assert longest(frames, GREEN) <= 4.2


def test_a_blackout_lasts_as_long_as_it_is_held():
    op = Operator(2.0)
    op.press("blackout", 0.0)
    for n in range(1, 151):
        op.keepalive("blackout", n / 5)
    assert "blackout" in op.active(30.1)
    assert "blackout" not in op.active(30.7)                  # the page went away: the lights are back
    assert op.press("blackout", 31.0) is None


def test_a_laser_pad_held_for_long_keeps_the_limit(live):
    bank = bank_with({"name": "Zielony", "mode": "hold", "parts": [{"set": "laser", "laser": "laser_green", "level": 0.35, "color": "#75ff00"}]})
    live.looks, live.show = Deck(bank, 2.0), show()

    def hold(now):
        live.looks.press("1", 0, now) if now == 0 else live.looks.keepalive("1", 0, now)
    assert 3 <= longest(play(live, 15, each=hold), GREEN) <= 4.2


@pytest.mark.parametrize("part", [{"set": "fog"}, {"set": "laser", "laser": "laser_green"},
                                  {"set": "intensity", "levels": {"laser_green": 1.0}}, {"set": "intensity", "levels": {"fog": 1.0}}])
def test_smoke_and_lasers_are_never_a_switch(part):
    rig = Rig.load()
    with pytest.raises(ValueError):
        validate_look({"name": "x", "mode": "toggle", "parts": [part]}, rig)
    if part["set"] != "intensity":
        validate_look({"name": "x", "mode": "hold", "parts": [part]}, rig)


def test_smoke_of_a_pad_without_a_level_ends_after_ten_seconds():
    deck = Deck(bank_with({"name": "Dym", "mode": "hold", "parts": [{"set": "fog"}]}), SPB)
    deck.press("1", 0, now=0.0)
    for n in range(1, 60):
        deck.keepalive("1", 0, now=n / 5)
    assert deck.status(11.0)["active"] == []


def test_my_blocks_slider_at_zero_takes_out_my_strobe_over_an_equal_light(live):
    s = show(mine("strobe", 1, 9, fixtures=["cob_1"], level=1.0, hz=10.0))
    s.items.insert(0, type(s.items[0])("auto", "hit", 1, 9, {"fixtures": ["cob_1"], "level": 1.0}))
    for level in (1.0, 0.99):
        s.items[1].params["level"] = level
        seen = {render(s, live.rig, 0.5 + n * 0.05, mix={"manual": 0.0})["cob_1"].intensity for n in range(8)}
        assert seen == {0.0}, level


def test_a_late_keepalive_does_not_bring_a_let_go_pad_back():
    deck = Deck(bank_with(STROBE), SPB)
    deck.press("1", 0, now=0.0)
    deck.keepalive("1", 0, now=2.0)                           # 0.6 s of silence had ended it
    assert deck.status(2.0)["active"] == []


# ---- 8.2
def test_a_frame_worked_out_long_ago_does_not_light_smoke(live):
    clock = [0.0]
    live.clock = lambda: clock[0]
    line, sent = StageLine(None, clock=live.clock), []
    lamps = type("Line", (), {"send": lambda self, *a: (line.send(*a), sent.append(line._now()))})()
    real = live.frames

    def slow(now):                                            # the lights' loop hangs for 2 s inside this frame
        frame = bytearray(512); frame[SMOKE] = 255; frame[300] = 9
        clock[0] += 2.0
        live.running = False
        real(now)
        return bytes(512), bytes(frame)
    live.frames, live.running = slow, True
    live._run(lamps, None)
    assert live.error is None and sent and sent[0][SMOKE] == 0


def test_closing_sends_no_lit_frame_any_more():
    usb = Interface()
    line = StageLine(usb, lambda _: None)
    woken = threading.Event()
    line.start()
    line.send(bytes([9]) * 512)
    assert until(lambda: len(usb.sent) > 2)

    class Slow(threading.Event):                              # the thread wakes only when closing has begun
        def wait(self, timeout=None):
            woken.set()
            line._quit.wait(2)
            return True
    line._fresh = Slow()
    assert woken.wait(2)
    before = len(usb.sent)
    line.close()
    assert all(f == bytes(512) for f in usb.sent[before:]) and usb.sent[-1] == bytes(512)


def test_a_failure_while_starting_still_ends_in_darkness(monkeypatch, tmp_path):
    import lightshow.live as L
    import lightshow.stage_line as S
    usb, gone = Interface(), []
    monkeypatch.setitem(__import__("sys").modules, "ssdmx", type("M", (), {"Micro": usb}))
    monkeypatch.setattr(L, "lights_out", lambda lv: (gone.append(lv), lights_out(lv)))
    monkeypatch.setattr(L, "on_window_closed", lambda what: (_ for _ in ()).throw(RuntimeError("nie wyszło")))
    monkeypatch.setattr(S, "print", lambda *a, **k: None, raising=False)
    with pytest.raises(RuntimeError, match="nie wyszło"):
        L.main(["--lamps", "--port", "0", "--show", str(MOVE)])
    assert gone and usb.closed == usb.opened and not gone[0].running and not gone[0].lamp_line.working


def test_a_track_that_could_not_be_read_is_tried_again(live, monkeypatch, tmp_path):
    from lightshow import audio, beats
    from lightshow.vdj_db import Track
    path, tries = r"H:\odlaczony.mp3", []
    live.analysis_dir, live.shows_dir = tmp_path, tmp_path
    live.tracks = {path.lower(): Track(GRID, 200.0, [], path)}
    monkeypatch.setattr(beats, "load", lambda *a, **k: tries.append(1))
    monkeypatch.setattr(audio, "compute_energy", lambda *a, **k: None)
    for n in (1, 2):
        live.read_audio(path)
        assert until(lambda: len(tries) == n and not any(j.is_alive() for j in live.audio_jobs.values()))
        time.sleep(0.05)


def test_the_strips_look_ahead_is_spread_over_the_frames():
    from lightshow.effects import FixtureState
    from lightshow.ha import Rehearsal
    rig = Rig.load()
    asked = []

    def frame(later):
        asked.append(later)
        return {k: FixtureState(intensity=1.0, color=(min(1.0, later / 20), 0.5, 0.0)) for k in rig.fixtures}, 0.5, {}
    whole, bits = Rehearsal(rig), Rehearsal(rig)
    whole.ahead(frame)
    for _ in range(40):
        before = len(asked)
        bits.look(frame)
        assert len(asked) - before <= 2
        if bits._plan is None:
            break
    assert bits._known == whole._known and len(bits._known) > 2
    bits.look(None)
    assert bits._known is None and bits._plan is None
