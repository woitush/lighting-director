"""What adds up is stopped at the end of the line, whoever asked for it."""
import copy

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.effects import FixtureState
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.safety import risky
from lightshow.show import Item, Show, load_show, made_safe, validate
from lightshow.stage_line import StageLine

GRID = Grid(bpm=120.0, first_beat=0.0)                      # a bar is 2 s
PATH = r"C:\Muzyka\proba.mp3"
FPS = 40


@pytest.fixture
def live():
    rig = Rig.load()
    return Live(load_show(MOVE), rig, copy.deepcopy(rig.cal), code="1", autoloops=autoloop_bank())


def show(*items):
    return Show({"path": PATH, "sections": [{"kind": "drop", "start_bar": 1, "end_bar": 100}]}, GRID, list(items))


def mine(effect, a, b, **params):
    return Item("reczne", effect, a, b, params)


def play(live, seconds, start=0.0, speed=1.0, each=None):
    """The lamps' frames while the track plays from `start` (seconds of the track)."""
    out = []
    live.transport.set(start, True, now=0.0)
    for n in range(int(seconds * FPS)):
        now = n / FPS
        live.transport.set(start + now * speed, True, now=now)
        if each:
            each(now)
        out.append(live.frames(now)[1])
    return out


def longest(frames, channel):
    best = run = 0
    for f in frames:
        run = run + 1 if f[channel] else 0
        best = max(best, run)
    return best / FPS


def rises(frames, channel, at=128):
    return sum(1 for a, b in zip(frames, frames[1:]) if a[channel] < at <= b[channel])


def test_two_laser_blocks_side_by_side_are_not_eight_seconds_of_laser(live):
    beside = [Item("auto", "laser", a, a + 2, {"laser": "laser_green"}) for a in (1, 3)]
    live.show = show(*beside)
    assert longest(play(live, 9), 160) <= 4.2
    live.show = show(mine("laser", 1, 5, laser="laser_green"))                        # the owner's own is his
    assert longest(play(live, 9), 160) > 7.8


def test_smoke_from_the_panel_and_a_look_together_keep_the_limit(live):
    live.show = show(mine("fog", 3, 7, level=1.0))                                  # 4 s - 12 s

    def hold(now):
        if now < 6:
            live.op.press("fog", now) if now == 0 else live.op.keepalive("fog", now)
    frames = play(live, 40, each=hold)
    assert longest(frames, 0) <= 10.2
    lit = [n / FPS for n, f in enumerate(frames) if f[190]]
    assert lit[-1] < 13                                                              # and then the pause


def test_many_hits_do_not_become_an_endless_strobe(live):
    live.show = show(*(mine("hit", 1 + n / 20, 1 + n / 20 + 0.02, fixtures=[*(f"par_rgb_{k}" for k in "abcd"), "par_rgbwauv_1", "par_rgbwauv_2", "cob_1", "cob_2"], level=1.0)
                       for n in range(100)))                                        # 10 a second for 10 s
    frames = play(live, 10)
    channel = live.rig.address("cob_1", "intensity") - 1
    assert rises(frames[:2 * FPS], channel, 200) >= 15 and rises(frames[int(3.4 * FPS):], channel, 200) <= 2


def test_a_strobe_as_long_as_allowed_plays_whole_and_so_does_the_next(live):
    lamps = [*(f"par_rgb_{k}" for k in "abcd"), "par_rgbwauv_1", "par_rgbwauv_2", "cob_1", "cob_2"]
    live.show = show(mine("strobe", 2, 3, fixtures=lamps, hz=10), mine("strobe", 11, 12, fixtures=lamps, hz=10))
    assert validate(live.show, live.rig) == []
    frames, channel = play(live, 24), live.rig.address("cob_1", "intensity") - 1
    assert rises(frames[2 * FPS:4 * FPS + 2], channel) >= 19 and rises(frames[20 * FPS:22 * FPS + 2], channel) >= 19


@pytest.mark.parametrize("speed", [0.8, 1.25])
def test_a_faster_deck_does_not_make_a_faster_strobe(live, speed):
    live.show = show(mine("strobe", 1, 2, fixtures=["cob_1", "cob_2"], hz=12))
    frames = play(live, 1.0, speed=speed)
    assert rises(frames, live.rig.address("cob_1", "intensity") - 1) <= 12


def test_a_blackout_stops_the_smoke_too(live):
    live.show = show(mine("fog", 1, 4, level=1.0))
    assert play(live, 1)[-1][190] == 255
    live.op.press("blackout", 1.0)
    assert live.frames(1.02)[1][190] == 0


def test_an_old_show_that_breaks_the_rules_is_played_without_what_breaks_them():
    rig = Rig.load()
    good = mine("hit", 5, 5.5, fixtures=["cob_1"])
    bad = show(mine("strobe", 1, 3, fixtures=["cob_1"], hz=16), Item("auto", "laser", 1, 10, {"laser": "laser_green"}), mine("hit", 4, 5, fixtures=["laser_rgb"]),
               mine("fog", 10, 12, level=1.0), mine("fog", 12.5, 14, level=1.0), good)
    safe, left_out = made_safe(bad, rig)
    assert validate(safe, rig) == [] and good in safe.items and any(i.effect == "fog" for i in safe.items) and len(left_out) == 4


def test_a_late_frame_never_holds_smoke_or_a_laser():
    clock = [0.0]
    line = StageLine(None, clock=lambda: clock[0], risky=risky(Rig.load()).values())
    line.send(bytes([200]) * 512)
    clock[0] = 0.4
    late = line._now()
    assert late[190] == 0 and late[160] == 0 and late[170] == 0 and late[30] == 200
    clock[0] = 1.2
    assert line._now() == bytes(512)


def test_one_bad_show_in_the_editor_does_not_stop_the_lights(live, tmp_path):
    from lightshow.ha import Rehearsal
    from lightshow.vdj_db import Track
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(100), [], PATH)}
    live.track_shows[PATH] = show(mine("nope", 1, 50))
    live.ha = Rehearsal(live.rig)
    live.set_desk(PATH, 3.0, True, 0.0)
    for n in range(5):
        assert len(live.frames(n / 40)[1]) == 512


def test_flashing_made_of_fades_or_uv_melts_too(live):
    fades = [mine("fade", 1 + n / 16, 1 + n / 16 + 1 / 32, **{"from": 0.0, "to": 0.0, "groups": ["heads", "pars", "cob"]}) for n in range(160)]
    everything = [*(f"par_rgb_{k}" for k in "abcd"), "par_rgbwauv_1", "par_rgbwauv_2", "cob_1", "cob_2"]
    live.show = show(Item("auto", "hit", 1, 20, {"fixtures": everything, "level": 1.0}), *fades)
    frames = play(live, 10)
    assert rises(frames[int(3.6 * FPS):], live.rig.address("cob_1", "intensity") - 1, 200) <= 2
    live.show = show(*(mine("uv", 1 + n / 16, 1 + n / 16 + 1 / 32, level=1.0) for n in range(160)))
    frames = play(live, 10)
    assert rises(frames[int(3.6 * FPS):], live.rig.address("par_rgbwauv_1", "uv") - 1, 200) <= 2
