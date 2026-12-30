"""The desk of the Występ page: held and switched buttons over a dark stage, muted groups, dark until the drop, let go of everything."""
import json

import pytest

from lightshow.effects import HEADS, PARS
from lightshow.home import HomeLights
from lightshow.pult import GROUPS
from lightshow.show import Item, Show
from test_crossfade import A, B, BLUE, RED, Mix, look
from test_live_hardening import live, request, server  # noqa: F401

COB = ("cob_1", "cob_2")
LAMPS = [{"key": "hue", "name": "h", "kind": "spot", "pos": [1, 1, 2], "quick": True},
         {"key": "hexa", "name": "x", "kind": "hexa", "pos": [1, 1, 2], "quick": True}]


def sections(*parts):
    return [{"kind": k, "start_bar": a, "end_bar": b} for k, a, b in parts]


ONE = sections(("break", 1, 21), ("drop", 21, 41), ("break", 41, 61), ("drop", 61, 81), ("outro", 81, 101))   # a bar is 2 s


@pytest.fixture
def mix():
    """Track A plays from 0:10, in a break; its drops are at 0:40 and 2:00."""
    a = look(A, RED, Item("auto", "hit", 1, 500, {"fixtures": list(COB)}), Item("auto", "uv", 1, 500, {"level": 1.0}))
    a.track["sections"] = ONE
    b = look(B, BLUE)
    b.track["sections"] = sections(("intro", 1, 11), ("drop", 11, 31))
    m = Mix(a, b)
    m.live.home = HomeLights(LAMPS, m.live.rig)
    from lightshow.home_show import HomeShow
    m.live.home_show = HomeShow(LAMPS, m.live.rig)
    m.deck(1, A, 10.0)
    m.run(1)
    return m


def out(m):
    """What goes to the lamps, by lamp."""
    seen = {}
    real = m.live.warden.step
    m.live.warden.step = lambda state, *a: (real(state, *a), seen.update(state))[0]
    try:
        m.live.frames(m.t)
    finally:
        m.live.warden.step = real
    return seen


def lit(m):
    s = out(m)
    return {k for k, v in s.items() if v.intensity > 0 or v.uv > 0}


def switch(m, name):
    assert m.live.op.press(name, m.t, latch=True) is None


# ---- switched on, without a finger on the button
def test_a_switched_button_stays_on_without_the_page(mix):
    switch(mix, "blackout")
    mix.run(30)
    assert lit(mix) == set()
    assert mix.live.op.status(mix.t)["holds"]["blackout"]["latched"]
    mix.live.op.release("blackout", mix.t)
    assert set(PARS) <= lit(mix)


def test_a_held_button_still_goes_with_the_page(mix):
    mix.live.op.press("blackout", mix.t)
    mix.run(1)
    assert set(PARS) <= lit(mix)


def test_switched_smoke_still_ends_after_ten_seconds(mix):
    switch(mix, "fog")
    mix.run(9)
    assert "fog" in lit(mix)
    mix.run(2)
    assert "fog" not in lit(mix)


# ---- what you hold shines over the dark
@pytest.mark.parametrize("dark", ["blackout", "quiet"])
def test_a_laser_over_the_dark_and_a_change_of_laser(mix, dark):
    switch(mix, dark) if dark == "blackout" else mix.live.quiet_until_drop(True, mix.t)
    switch(mix, "laser_green")
    assert lit(mix) == {"laser_green"}
    switch(mix, "laser_rgb")
    mix.live.op.release("laser_green", mix.t)
    assert lit(mix) == {"laser_rgb"}


def test_your_laser_has_no_longest_time(mix):
    switch(mix, "laser_green")
    mix.run(25)                                              # past the automation's two bars, and past its drop
    assert "laser_green" in lit(mix)


def test_a_switched_laser_goes_out_when_the_music_stops(mix):
    switch(mix, "laser_green")
    switch(mix, "blackout")
    mix.run(1)
    mix.short(0x90, 0x10, 0, mix.t)
    mix.playing[1] = False
    mix.run(1)
    assert lit(mix) == set() and not mix.live.op.status(mix.t)["holds"]["laser_green"]["on"]
    assert mix.live.op.status(mix.t)["holds"]["blackout"]["on"]
    switch(mix, "laser_green")                               # pressed while it stands: a try, your word
    mix.run(1)
    assert "laser_green" in lit(mix)


@pytest.mark.parametrize("name,lamps", [("flash", {*PARS, *HEADS, *COB}), ("fog", {"fog"}), ("uv", {"par_rgbwauv_1", "par_rgbwauv_2"})])
def test_flash_smoke_and_uv_over_a_blackout(mix, name, lamps):
    switch(mix, "blackout")
    switch(mix, name)
    assert lit(mix) == lamps


def test_the_shows_own_smoke_and_laser_stay_dark_under_a_blackout(mix):
    show = mix.live.track_shows[A]
    show.items += [Item("reczne", "fog", 1, 50, {"level": 1.0}), Item("reczne", "laser", 1, 50, {"laser": "laser_green"})]
    assert {"fog", "laser_green"} <= lit(mix)
    switch(mix, "blackout")
    assert lit(mix) == set()


def test_switched_uv_follows_the_shows_dark_moments_but_not_a_muted_group(mix):
    show = mix.live.track_shows[A]
    show.items[:] = [i for i in show.items if i.effect != "uv"]
    switch(mix, "uv")
    assert "par_rgbwauv_1" in lit(mix)
    mix.live.op.mute("pars", True)
    assert {"par_rgbwauv_1", "par_rgbwauv_2"} == lit(mix) & set(PARS)
    show.items.append(Item("auto", "blackout", 1, 500, {}))
    assert lit(mix) == set()


# ---- muted groups
@pytest.mark.parametrize("group,lamps", [("pars", {"par_rgb_a", "par_rgb_b", "par_rgb_c", "par_rgb_d"}), ("heads", set(HEADS)), ("cob", set(COB))])
def test_a_muted_group_is_dark_and_the_rest_plays_on(mix, group, lamps):
    before = lit(mix)
    assert lamps <= before
    mix.live.op.mute(group, True)
    assert lit(mix) == before - lamps
    mix.live.op.mute(group, False)
    assert lit(mix) == before


def test_muted_uv_leaves_the_colours_of_the_big_pars(mix):
    assert out(mix)["par_rgbwauv_1"].uv > 0
    mix.live.op.mute("uv", True)
    assert out(mix)["par_rgbwauv_1"].uv == 0 and out(mix)["par_rgbwauv_1"].intensity > 0


def test_muted_lasers_are_the_shows_only(mix):
    mix.live.track_shows[A].items.append(Item("reczne", "laser", 1, 500, {"laser": "laser_green"}))
    assert "laser_green" in lit(mix)
    mix.live.op.mute("lasers", True)
    assert "laser_green" not in lit(mix)
    switch(mix, "laser_rgb")
    assert "laser_rgb" in lit(mix)


def test_a_muted_home_goes_dark_and_the_stage_plays_on(mix):
    assert sum(mix.live.home.now["hue"]) > 0
    mix.live.op.mute("home", True)
    mix.run(3)
    assert sum(sum(v) for v in mix.live.home.now.values()) < 0.02 and set(PARS) <= lit(mix)


def test_an_unknown_group_is_refused(mix):
    with pytest.raises(ValueError):
        mix.live.op.mute("kuchnia", True)
    assert set(GROUPS) == {"pars", "heads", "cob", "uv", "lasers", "home"}


def test_muted_groups_are_for_the_performance_not_for_the_editor(mix):
    for group in GROUPS:
        mix.live.op.mute(group, True)
    base = {k: s for k, s in out(mix).items()}
    for s in base.values():
        s.intensity = 0.5
    seen = mix.live._layers(base, 5.0, 0.0, mix.t, False)
    assert seen["par_rgb_a"].intensity == 0.5 and seen["laser_green"].intensity == 0        # muted lasers stay dark there too


# ---- dark until the drop
def test_dark_until_the_drop_and_the_light_comes_back_by_itself(mix):
    mix.live.quiet_until_drop(True, mix.t)
    mix.run(28)                                              # 0:39
    assert lit(mix) == set() and json.loads(mix.live.event(mix.t, None))["status"]["quiet"]
    mix.run(1.2)                                             # 0:40.2, the drop
    assert set(PARS) <= lit(mix) and not json.loads(mix.live.event(mix.t, None))["status"]["quiet"]


def test_hue_shines_on_while_the_rest_is_dark(mix):
    mix.live.quiet_until_drop(True, mix.t)
    mix.run(4)
    assert sum(mix.live.home.now["hue"]) > 0.05 and sum(mix.live.home.now["hexa"]) < 0.02


def test_hue_shines_on_when_it_only_follows_the_stage(mix):
    mix.live.track_shows[A].track["home"] = "follow"
    mix.run(2)
    was = mix.live.home.now["hue"]
    assert sum(was) > 0.05
    mix.live.quiet_until_drop(True, mix.t)
    mix.run(2)
    assert mix.live.home.now["hue"] == pytest.approx(was, abs=0.05) and sum(mix.live.home.now["hexa"]) < 0.02


def test_pressed_on_a_drop_it_waits_for_the_next_one(mix):
    mix.run(35)                                              # 0:46, in the first drop
    mix.live.quiet_until_drop(True, mix.t)
    mix.run(70)
    assert lit(mix) == set()
    mix.run(6)                                               # past 2:00
    assert set(PARS) <= lit(mix)


def test_a_jump_into_the_drop_ends_it_too(mix):
    mix.live.quiet_until_drop(True, mix.t)
    mix.at[1] = 130.0
    mix.run(1)
    assert set(PARS) <= lit(mix)


def test_after_the_last_drop_it_waits_for_the_next_track(mix):
    mix.at[1] = 165.0
    mix.run(1)
    mix.live.quiet_until_drop(True, mix.t)
    mix.fader(1, 0)
    mix.deck(2, B, 5.0)
    mix.run(3)
    assert mix.live.follower.path == B and lit(mix) == set()
    mix.run(13)
    assert set(PARS) <= lit(mix)


def test_a_track_without_known_drops_refuses_it_and_ends_it(mix):
    mix.live.track_shows[B].track.pop("sections")
    mix.live.quiet_until_drop(True, mix.t)
    mix.fader(1, 0)
    mix.deck(2, B, 5.0)
    mix.run(3)
    assert set(PARS) <= lit(mix)                             # never dark for good
    with pytest.raises(ValueError):
        mix.live.quiet_until_drop(True, mix.t)


def test_it_can_be_ended_by_hand(mix):
    mix.live.quiet_until_drop(True, mix.t)
    mix.live.quiet_until_drop(False, mix.t)
    assert set(PARS) <= lit(mix)


def test_the_strips_know_ahead_that_the_drop_comes(mix):
    seen = []
    mix.live.ha = type("Strips", (), {"see": lambda self, *a: None, "look": lambda self, frame: seen.append(frame), "shown": {}})()
    mix.live.quiet_until_drop(True, mix.t)
    mix.run(27)                                              # 0:38
    now, later = seen[-1](0.5)[2], seen[-1](3.0)[2]
    assert sum(now["hexa"]) == 0 and sum(later.get("hexa") or (1,)) > 0


# ---- another loop, and everything let go
def test_another_loop_instead_of_the_show_and_back(mix):
    mix.live.another_loop()
    first = mix.live.autoloops.choice
    assert mix.live.autoloops.on
    mix.live.another_loop()
    assert mix.live.autoloops.choice != first
    mix.live.leave_loops()
    mix.run(0.2)
    assert not mix.live.autoloops.on and mix.par() == (1, 0, 0)


def test_leaving_the_loops_of_a_track_without_a_show_never_leaves_it_dark(mix):
    mix.live.track_shows["C.mp3"] = None
    mix.deck(1, "C.mp3", 5.0)
    mix.run(1)
    assert mix.live.autoloops.on
    mix.live.another_loop()
    mix.live.leave_loops()
    mix.run(0.2)
    assert mix.live.autoloops.on


def test_let_go_of_everything(mix):
    before = lit(mix)
    op = mix.live.op
    for name in ("blackout", "laser_green", "uv", "strobe"):
        switch(mix, name)
    op.set(palette="Deep Red", heads="up", master=0.2)
    for group in ("pars", "home", "lasers"):
        op.mute(group, True)
    mix.live.quiet_until_drop(True, mix.t)
    mix.live.another_loop()
    mix.live.let_go_of_everything(mix.t)
    mix.run(0.2)
    status = op.status(mix.t)
    assert lit(mix) == before and mix.par() == (1, 0, 0)
    assert not any(h["on"] for h in status["holds"].values()) and status["palette"] is None and status["master"] == 1.0
    assert status["muted"] == ["lasers"]                     # put out for the evening: only their own button brings them back


# ---- over the network
def test_the_page_can_ask_for_all_of_it(live, server):  # noqa: F811
    assert request(server, "POST", "/panel/press", {"name": "blackout", "latch": True})[0] == 200
    assert request(server, "POST", "/panel/mute", {"group": "heads", "on": True})[0] == 200
    assert request(server, "POST", "/panel/mute", {"group": "kuchnia", "on": True})[0] == 400
    status, body, _ = request(server, "POST", "/panel/quiet", {"on": True})
    assert status == 200 and (json.loads(body)["ok"] or "drop" in json.loads(body)["reason"])
    assert request(server, "POST", "/autoloops/another", {})[0] == 409        # this program has no loops
    assert request(server, "POST", "/autoloops/leave", {})[0] == 200
    assert request(server, "POST", "/panel/let-go", {})[0] == 200
    assert not live.op.holds


def test_another_loop_without_any_loops_never_stops_the_lights(mix):
    for bank in mix.live.autoloops.bank.values():
        bank[:] = [None] * len(bank)
    before = lit(mix)
    with pytest.raises(ValueError):
        mix.live.another_loop()
    assert lit(mix) == before
    mix.live.autoloops.on = True                             # VirtualDJ silent, a track without a show: they start by themselves
    mix.live.frames(mix.t)
    json.loads(mix.live.event(mix.t, None))
