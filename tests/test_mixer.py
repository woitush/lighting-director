"""The live mixer of the Występ page: group faders, automation vs your recordings, movement rate and size,
strobe rate. Live only: nothing is written into a show."""

import json
import math
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.effects import HEADS, PARS, Ctx, FixtureState
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.mixer import DEFAULT, MotionClock, apply_groups, check
from lightshow.moves import move
from lightshow.rig import Rig
from lightshow.show import STROBE_MAX_HZ, Item, Show, load_show

GRID = Grid(bpm=120.0, first_beat=0.0)


@pytest.fixture
def rig():
    return Rig.load()


def _frame(rig, level=0.8, hz=0.0):
    return {k: FixtureState(intensity=level, strobe_hz=hz) for k in rig.fixtures}


def test_group_faders_scale_only_their_lamps(rig):
    frame = apply_groups(_frame(rig), DEFAULT | {"heads": 0.5, "cob": 0.0})
    assert all(frame[k].intensity == pytest.approx(0.4) for k in HEADS)
    assert all(frame[k].intensity == pytest.approx(0.8) for k in PARS)
    assert frame["cob_1"].intensity == 0 and frame["cob_2"].intensity == 0


def _flashes(show, rig, rate, key="par_rgb_a", seconds=2.0, fps=200):
    """How many times the lamp lights up in `seconds` (the light itself, not a field)."""
    lit, count = False, 0
    for k in range(int(seconds * fps)):
        on = render(show, rig, GRID.seconds_at(3) + k / fps, mix={"strobe_rate": rate})[key].intensity > 0
        count += on and not lit
        lit = on
    return count


def test_strobe_knob_changes_how_fast_the_light_flashes_and_never_past_the_limit(rig):
    show = _show([Item("reczne", "strobe", 1, 9, {"fixtures": list(PARS), "hz": 8.0, "color": "#ffffff",
                                                   "level": 1.0, "lane": "Rec 3"})])
    assert 15 <= _flashes(show, rig, 1.0) <= 17
    assert 7 <= _flashes(show, rig, 0.5) <= 9
    assert _flashes(show, rig, 2.0) <= STROBE_MAX_HZ * 2 + 1          # 16 Hz asked: the 12 Hz limit holds
    frame = apply_groups(_frame(rig, hz=0.0), DEFAULT | {"strobe_rate": 2.0})
    assert frame["par_rgb_a"].strobe_hz == 0                          # no strobe stays no strobe


def test_check_refuses_what_is_out_of_range():
    assert check({"heads": 0.3}) == {"heads": 0.3}
    for bad in ({"heads": 1.2}, {"heads": -0.1}, {"move_rate": 0.0}, {"move_rate": 5}, {"move_size": 3},
                {"strobe_rate": 0.1}, {"nope": 1}, {"heads": "x"}, {"heads": True}):
        with pytest.raises(ValueError):
            check(bad)


def _heads(rig, bar, **ctx_kw):
    frame = {k: FixtureState() for k in rig.fixtures}
    spec = {"position": "center", "motion": "circle", "cycle": 2, "step": False, "phase": "together",
            "size": "medium", "level": 0.9, "color": "#ffffff"}
    move(Ctx(rig, frame, spec, bar, None, **ctx_kw))
    return [frame[h].target for h in HEADS]


def _angle(rig, head, a, b):
    p = rig.fixtures[head].pos
    u = [x - y for x, y in zip(a, p)]
    v = [x - y for x, y in zip(b, p)]
    cos = sum(x * y for x, y in zip(u, v)) / math.hypot(*u) / math.hypot(*v)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


def test_movement_rate_is_the_motion_clock_and_size_the_amplitude(rig):
    assert _heads(rig, 10.0, motion_bar=11.0) == _heads(rig, 11.0)
    still = _heads(rig, 10.0, motion_size=0.0)
    assert still == _heads(rig, 10.6, motion_size=0.0)        # no size: no movement
    centre = still[0]
    wide = [_angle(rig, HEADS[0], centre, _heads(rig, b)[0]) for b in (10.0, 10.5)]
    small = [_angle(rig, HEADS[0], centre, _heads(rig, b, motion_size=0.5)[0]) for b in (10.0, 10.5)]
    assert small[0] < wide[0] and small[1] < wide[1]


def _show(items, track=None):
    return Show(track=track or {"path": "x"}, grid=GRID, items=items)


def test_layer_faders_dim_the_automation_or_your_recordings(rig):
    auto = Item("auto", "hit", 1, 9, {"fixtures": list(PARS), "color": "#ff0000", "level": 1.0})
    mine = Item("reczne", "hit", 1, 9, {"fixtures": ["cob_1"], "color": "#ffffff", "level": 1.0, "lane": "Rec 3"})
    show = _show([auto, mine])
    frame = render(show, rig, GRID.seconds_at(2), mix={"auto": 0.25, "manual": 1.0})
    assert frame["par_rgb_a"].intensity == pytest.approx(0.25) and frame["cob_1"].intensity == pytest.approx(1.0)
    frame = render(show, rig, GRID.seconds_at(2), mix={"auto": 1.0, "manual": 0.0})
    assert frame["par_rgb_a"].intensity == pytest.approx(1.0) and frame["cob_1"].intensity == 0


def test_motion_clock_at_the_rate_still_on_pause_same_step_on_a_loop_and_back_in_step(rig):
    clock = MotionClock(step_max=0.5)
    assert clock.offset_at(10.0, 1.0, "a") == 0                # 100 %: the music's own time, nothing added
    clock.offset_at(10.0, 2.0, "a")
    assert clock.offset_at(10.25, 2.0, "a") == pytest.approx(0.25)    # twice as fast: a quarter more
    assert clock.offset_at(10.25, 2.0, "a") == pytest.approx(0.25)    # paused: the heads stand still
    before = clock.offset
    assert clock.offset_at(2.0, 2.0, "a") == pytest.approx(before)   # a loop or a jump keeps the step
    for k in range(1, 400):                                            # back at 100 %: in step again, gently
        off = clock.offset_at(2.0 + k * 0.025, 1.0, "a")
        assert abs(off) <= before
    assert off == 0
    clock.offset_at(5.0, 2.0, "a"); clock.offset_at(5.4, 2.0, "a")
    assert clock.offset_at(0.0, 2.0, "b") == 0                         # another track starts in step


def test_paused_show_keeps_the_heads_still_and_play_does_not_jerk(rig):
    spec = {"position": "center", "motion": "circle", "cycle": 2, "step": False, "phase": "together",
            "size": "medium", "level": 0.9, "color": "#ffffff"}
    live = Live(_show([Item("auto", "move", 1, 400, spec)]), rig, rig.cal, code="1234")
    seen = []
    real = live._finish
    def spy(base, *a, **kw):
        seen.append(base["head_1"].target)
        return real(base, *a, **kw)
    live._finish = spy
    live.transport.set(30.0, True, 0.0)
    live.frames(0.0)
    live.transport.set(30.0, False, 0.0)                          # pause
    for k in range(1, 40):
        live.frames(k * 0.1)
    assert len({tuple(round(c, 6) for c in t) for t in seen[1:]}) == 1    # still while paused
    live.transport.set(30.0, True, 4.0)                           # play again: the next frame is a small step
    live.frames(4.0); live.frames(4.025)
    assert _angle(rig, "head_1", seen[-3], seen[-1]) < 3


@pytest.fixture
def http(rig):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield live, f"http://127.0.0.1:{server.server_address[1]}"
    live.stop()
    server.shutdown()


def _post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


def test_http_mix_set_read_and_reset(http):
    live, base = http
    assert json.loads(urllib.request.urlopen(base + "/live/mix").read())["mix"] == DEFAULT
    _post(base, "/live/mix", {"heads": 0.4, "move_rate": 0.5})
    got = json.loads(urllib.request.urlopen(base + "/live/mix").read())["mix"]
    assert got["heads"] == 0.4 and got["move_rate"] == 0.5 and live.mix["heads"] == 0.4
    with pytest.raises(urllib.error.HTTPError) as bad:
        _post(base, "/live/mix", {"heads": 7})
    assert bad.value.code == 400
    _post(base, "/live/mix", {"reset": True})
    assert live.mix == DEFAULT


def test_the_smoke_button_has_a_strength():
    from conftest import MOVE
    from lightshow.live import Live
    from lightshow.rig import Rig
    from lightshow.show import load_show
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1")
    live.op.press("fog", 0.0)
    assert live.frames(0.05)[1][190] == 255
    live.mix |= check({"fog": 0.4})
    sim, lamps = live.frames(0.1)
    assert sim[190] == lamps[190] == 102
    with pytest.raises(ValueError):
        check({"fog": 0.0})                                   # a button that does nothing would only confuse
