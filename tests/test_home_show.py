"""The home lamps' own part of the show: the automation's ideas, the owner's blocks on "Dom", and who wins when."""
import json
import math

import pytest

from conftest import LIGHTS
from lightshow.beats import Beats
from lightshow.editor import EditorError
from lightshow.effects import PARS
from lightshow.engine import render
from lightshow.flicker import CALM_PER_S
from lightshow.grid import Grid
from lightshow.ha import LAMPS, HaLights
from lightshow.home import FULL
from lightshow.home_show import GROUPS, LOOKS, HomeShow, palette, plan
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show, save_show, validate

RED, BLUE = "#ff0000", "#0000ff"
SECTIONS = [("intro", 1, 9), ("groove", 9, 25), ("break", 25, 33), ("build", 33, 41), ("drop", 41, 57), ("outro", 57, 65)]


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


@pytest.fixture(scope="module")
def home(rig):
    return HomeShow(LIGHTS, rig)


def show(*items, bpm=128.0, colours=(RED, BLUE), **track):
    base = {"par_colors": [colours[n % len(colours)] for n in range(6)], "head_colors": [colours[0]] * 4, "par_level": 1.0, "head_level": 1.0}
    return Show({"path": "x.mp3", "style": "bigroom", "sections": [{"kind": k, "start_bar": a, "end_bar": b} for k, a, b in SECTIONS]} | track,
                Grid(bpm, 0.0), [Item("auto", "palette", 1, 65, base), *items])


def block(start, end, look="color", lamps=("spots",), **params):
    return Item("reczne", "home", start, end, {"look": look, "lamps": list(lamps), "lane": "Dom"} | params)


SPOTS = [l["key"] for l in LIGHTS if l["kind"] == "spot"]
sums = lambda got, keys: [sum(got[k]) for k in keys]


# ---- the automation
def test_every_lamp_has_a_part_in_every_section_and_stays_within_its_brightness(home):
    s = show()
    for bar in (n / 7 for n in range(7, 64 * 7)):
        got = home.shine(s, bar)
        assert set(got) == {l["key"] for l in LIGHTS}
        assert all(0 <= v <= FULL + 1e-9 for rgb in got.values() for v in rgb), bar
    assert home.shine(s, 65.0) == {}                         # past the track: they follow the stage


def test_the_colours_are_the_shows(home, rig):
    assert palette(show(), rig, 10) == [(1.0, 0.0, 0.0), (0.0, 0.0, 1.0)]
    got = home.shine(show(), 14.3)
    assert all(rgb[1] < 0.35 * FULL for rgb in got.values())       # red and blue only: nothing green
    assert palette(Show({}, Grid(128, 0), []), rig, 3) == []


def test_a_wave_runs_along_the_spots_and_a_build_speeds_it_up(home):
    s = show()
    build = lambda bar: max(range(len(SPOTS)), key=lambda n: sums(home.shine(s, bar), SPOTS)[n])
    def steps(a, b):
        seen = [build(a + (b - a) * n / 400) for n in range(400)]
        return sum(x != y for x, y in zip(seen, seen[1:]))
    assert steps(39, 41 - 0.05) > 1.5 * steps(33, 35) > 0


def test_a_drop_starts_with_everything_and_is_brighter_than_the_break(home):
    s = show()
    hit, calm = home.shine(s, 41.001), home.shine(s, 28.0)
    quick = [l["key"] for l in LIGHTS if l.get("quick")]
    assert all(min(hit[k]) > 0.8 * FULL for k in quick)            # white, all of them at once
    assert sum(sums(hit, calm)) > 2 * sum(sums(calm, calm))


def changes(home, s, key, a, b):
    """The bars at which this lamp jumps to another colour."""
    rows = [(a + n / 40, home.shine(s, a + n / 40)[key]) for n in range(int((b - a) * 40))]
    return [bar for (_, was), (bar, now) in zip(rows, rows[1:]) if max(abs(x - y) for x, y in zip(was, now)) > 0.1]


def test_the_strips_take_a_new_colour_every_two_bars_and_the_monitor_lamp_every_four(home):
    for key, bars in (("listwa_d", 2), ("listwa_b", 2), ("podloga", 2), ("monitor", 4)):
        seen = changes(home, show(), key, 41, 57)
        assert len(seen) >= 16 / bars - 2, key
        assert all(b - a >= bars - 0.1 for a, b in zip(seen, seen[1:])), key


def test_a_block_on_the_strips_is_as_lively_as_the_automation_and_never_dims_by_itself(home):
    s = show(block(33, 57, "swap", ["strips", "back"], colors=[RED, BLUE]))
    assert changes(home, s, "listwa_d", 41.1, 57) == pytest.approx([43, 45, 47, 49, 51, 53, 55], abs=0.05)
    assert changes(home, s, "monitor", 41.1, 57) == pytest.approx([45, 49, 53], abs=0.05)
    assert {round(max(home.shine(s, 33.5 + n)["listwa_d"]), 6) for n in range(20)} == {round(0.9 * FULL, 6)}      # their block, their brightness: no dip before the drop
    fast = show(block(41, 57, "swap", ["strips"], colors=[RED, BLUE]), bpm=174.0)
    assert changes(home, fast, "listwa_d", 41.1, 57) == pytest.approx([45, 49, 53], abs=0.05)


def test_in_a_fast_track_the_strips_never_change_quicker_than_their_orders_go_out(home):
    pace = LAMPS["light.przyklad_podloga"]["every_s"]
    for bpm in (100.0, 128.0, 140.0, 142.0, 150.0, 174.0, 200.0):
        s = show(bpm=bpm)
        seen = changes(home, s, "listwa_d", 41, 57)
        assert seen and all((b - a) * s.grid.seconds_per_bar > pace for a, b in zip(seen, seen[1:])), bpm


def test_the_strips_go_down_just_before_a_drop_and_open_with_it(home):
    s = show()
    for key in ("listwa_d", "podloga"):
        climbing, low, drop = (max(home.shine(s, bar)[key]) for bar in (38.9, 40.5, 41.1))
        assert low < 0.5 * climbing and drop > 2.5 * low and drop > 0.8 * FULL, key
    assert max(home.shine(s, 40.5)["monitor"]) > max(home.shine(s, 38.9)["monitor"])        # too slow to come back in time


def test_nothing_changes_on_the_strips_while_they_wait_for_the_drop(home):
    sections = [{"kind": k, "start_bar": a, "end_bar": b} for k, a, b in (("groove", 1, 8), ("break", 8, 24), ("drop", 24, 40))]
    s = show(sections=sections)                                    # a drop off the two-bar rhythm of the colours
    seen = {home.shine(s, 22 + n / 20)["listwa_d"] for n in range(40)}
    assert len({tuple(round(v / max(rgb), 3) for v in rgb) for rgb in seen}) == 1


def test_an_intro_of_one_hue_still_moves_on_the_strips(home):
    s = show(colours=("#1155ff", "#1177ff"))
    seen = [home.shine(s, 1 + n / 4)["listwa_d"] for n in range(32)]
    pure = [tuple(v / max(rgb) for v in rgb) for rgb in seen]
    assert max(max(abs(a - b) for a, b in zip(x, y)) for x in pure for y in pure) > 0.35
    assert all(rgb[2] == max(rgb) for rgb in seen)                 # a neighbour of the show's blue, never a strange colour


def test_staged_dynamics_bring_the_room_in_before_the_stage(home):
    s = show(staged_dynamics=True)
    s.items.clear()                                               # still a visible house intro while the stage is dark
    keys = home.groups
    early, walls, full = [home.shine(s, bar) for bar in (1.25, 4.5, 8.75)]
    assert all(max(early[k]) > 0.1 for k in keys["strips"])
    assert all(not any(early[k]) for g in ("spots", "hexa", "glide") for k in keys[g])
    assert any(max(walls[k]) > 0.10 for g in ("hexa", "glide") for k in keys[g])
    assert all(not any(walls[k]) for k in keys["spots"])
    assert any(max(full[k]) > 0.07 for k in keys["spots"])
    quiet = home.shine(s, 28.5)
    climax = home.shine(s, 41.0)
    assert all(not any(quiet[k]) for g in ("spots", "glide") for k in keys[g])
    assert all(max(climax[k]) > max(quiet[k]) for g in ("spots", "hexa", "glide") for k in keys[g])


def test_staged_scene_scope_keeps_home_independent_and_manual_blocks_win(home):
    layer = Item("auto", "stage_scene", 28, 30, {"pattern": "heads"})
    manual = block(28, 29, colors=["#00ff00"])
    scoped = Item("auto", "stage_scene", 31, 32, {"pattern": "dark", "director_scope": [[31, 32, [PARS[0]]]]})
    s = show(layer, manual, scoped, staged_dynamics=True)
    assert all(home.shine(s, 28.5)[k] == (0.0, FULL, 0.0) for k in home.groups["spots"])
    assert all(not any(rgb) for rgb in home.shine(s, 29.5).values())
    assert any(max(home.shine(s, 31.5)[k]) > 0 for k in home.groups["strips"])
    assert home.shine(show(staged_dynamics=False), 1.25) == home.shine(show(), 1.25)


def test_staged_home_explicit_group_override_can_keep_a_single_layer(home):
    stage = Item("auto", "stage_scene", 28, 30, {"pattern": "dark"})
    s = show(stage, staged_dynamics=True, staged_home=[[28, 29, ["glide"]]])
    got = home.shine(s, 28.5)
    assert all(bool(any(rgb)) == (key in home.groups["glide"]) for key, rgb in got.items())
    assert all(not any(rgb) for rgb in home.shine(s, 29.5).values())


def test_no_more_flashes_than_the_room_may_have(home):
    kicks = [[1 + n / 16, 1.0] for n in range(64 * 16)]            # sixteenths: far too fast to flash with
    beats = Beats({"kick": kicks, "clap": [], "hat": [], "stop": []})
    for s in (show(), show(bpm=240.0), show(sense=1.0, beats=beats)):
        for a, b in ((9, 25), (41, 57)):
            step = 1 / 40 / s.grid.seconds_per_bar
            rows = [sum(sums(home.shine(s, a + 1 + n * step), SPOTS)) for n in range(int((b - a - 1) / step))]
            ups = [n for n in range(2, len(rows)) if rows[n] > 1.25 * rows[n - 1] + 0.05]
            starts = [n for k, n in enumerate(ups) if k == 0 or n - ups[k - 1] > 2]
            for n in starts:                                       # in any one second
                assert sum(n <= m < n + 40 for m in starts) <= math.ceil(CALM_PER_S), (s.grid.bpm, a)


def test_the_slider_makes_the_pulse_deeper(home):
    beats = Beats({"kick": [[1 + n / 4, 1.0] for n in range(256)], "clap": [], "hat": [], "stop": []})
    def depth(sense):
        s = show(block(9, 25, "pulse", colors=[RED]), sense=sense, beats=beats)
        rows = [sum(sums(home.shine(s, 10 + n / 100), SPOTS)) for n in range(100)]
        return max(rows) - min(rows)
    assert depth(1.0) > 1.3 * depth(0.1)


def test_silence_and_the_blink_before_a_drop_darken_the_quick_lamps_only(home):
    beats = Beats({"kick": [], "clap": [], "hat": [], "stop": [[12.0, 12.5]]})
    s = show(sense=1.0, beats=beats)
    for bar in (12.2, 40.99):
        got = home.shine(s, bar)
        assert sum(sums(got, SPOTS)) == 0 and sum(got["hexa"]) == 0 and sum(got["podloga"]) > 0


# ---- who decides
def test_switched_off_or_with_the_automation_muted_they_follow_the_stage(home):
    assert home.shine(show(home="follow"), 10) == {} == home.shine(show(auto_mute=True), 10)
    assert plan(show(home="follow").track) == []


def test_your_block_wins_on_its_lamps_and_the_automation_keeps_the_rest(home):
    s = show(block(10, 12, colors=["#00ff00"]))
    got, plain = home.shine(s, 11), home.shine(show(), 11)
    assert all(got[k] == (0.0, pytest.approx(FULL), 0.0) for k in SPOTS)
    assert got["hexa"] == plain["hexa"] and home.shine(s, 12) == home.shine(show(), 12)
    alone = home.shine(show(block(10, 12, colors=["#00ff00"]), auto_mute=True), 11)
    assert set(alone) == set(SPOTS)                                # Manual: only your block, the others follow the stage


def test_the_later_of_two_blocks_wins_and_a_muted_lane_is_silent(home):
    two = [block(10, 14, colors=["#00ff00"]), block(11, 12, "dark")]
    assert sum(sums(home.shine(show(*two), 11.5), SPOTS)) == 0 < sum(sums(home.shine(show(*two), 12.5), SPOTS))
    lanes = [{"name": "Dom", "group": "home", "mute": True}]
    assert home.shine(show(*two, lanes=lanes), 11.5) == home.shine(show(), 11.5)


def test_a_blackout_takes_them_too_and_brightness_blocks_dim_the_automation(home):
    dark = home.shine(show(Item("reczne", "blackout", 10, 11, {"lane": "Rec 3"})), 10.5)
    assert set(dark) == {l["key"] for l in LIGHTS} and all(v == (0, 0, 0) for v in dark.values())
    faded = home.shine(show(Item("reczne", "fade", 10, 12, {"from": 0.5, "to": 0.5, "groups": ["heads", "pars"]})), 11)
    assert faded["podloga"] == pytest.approx([v / 2 for v in home.shine(show(), 11)["podloga"]])


def test_every_look_plays_on_every_lamp(home):
    for look in LOOKS:
        s = show(block(10, 12, look, GROUPS, colors=[RED, BLUE]))
        seen = [home.shine(s, 10 + n / 20) for n in range(40)]
        assert all(set(g) == {l["key"] for l in LIGHTS} for g in seen)
        lit = max(sum(map(sum, g.values())) for g in seen)
        assert lit == 0 if look == "dark" else lit > 1, look


def test_home_blocks_change_nothing_on_the_stage(rig):
    a, b = show(), show(block(10, 12, "hit", GROUPS))
    assert all(render(a, rig, s / 10) == render(b, rig, s / 10) for s in range(150, 250))


def test_bad_blocks_are_refused(rig):
    good = {"look": "wave", "lamps": ["spots"]}
    assert validate(show(block(10, 12)), rig) == []
    for bad in ({"look": "stroboskop"}, {"look": "rush"}, {"lamps": []}, {"lamps": ["kuchnia"]}, {"lamps": [["spots"]]}, {"colors": []}, {"colors": ["red"]},
                {"colors": [RED] * 5}, {"level": 2}, {"level": True}, {"level": float("nan")}, {"skip": "x"}):
        assert len(validate(show(Item("reczne", "home", 10, 12, good | bad)), rig)) == 1, bad
    assert validate(show(home="kuchnia"), rig)


# ---- in the editor
def test_blocks_in_the_editor(tmp_path):
    rig = Rig.load()
    live = Live(show(), rig, rig.cal, code="1234")
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.track_shows["x.mp3"] = live.show                          # as if it had just been made for this track
    ed = live.editor()
    path = "x.mp3"
    n = ed.add_home(path, 10, 14, "hit", ["glide", "spots"], [RED])
    item = next(i for i in ed.state(path)["items"] if i["id"] == n)
    assert (item["look"], item["groups"], item["colors"], item["label"], item["lane"]) == ("hit", ["spots", "glide"], [RED], "Błysk", "Dom")
    before = live.home_show.shine(live.show, 11.0)
    ed.split_items(path, [n], 10.5)                                # a cut changes nothing in the light
    assert live.home_show.shine(live.show, 11.0) == {k: pytest.approx(v) for k, v in before.items()}
    ed.set_home(path, n, {"look": "wave", "colors": None})
    item = next(i for i in ed.state(path)["items"] if i["id"] == n)
    assert item["look"] == "wave" and item["colors"] is None
    with pytest.raises(EditorError):
        ed.set_home(path, n, {"lamps": []})
    with pytest.raises(EditorError):
        ed.add_home(path, 60, 90)
    assert ed.state(path)["home_auto"][0]["label"] == "Przelew"
    ed.set_home_auto(path, False)
    assert ed.state(path)["home_auto"] == [] and not ed.state(path)["home_own"]
    ed.undo(path)
    assert ed.state(path)["home_own"] and ed.state(path)["home_auto"]
    save_show(live.show, tmp_path / "again.json")
    assert [i.params for i in load_show(tmp_path / "again.json").items] == [i.params for i in live.show.items]


# ---- while it plays
@pytest.fixture
def live(rig):
    one = Live(show(block(10, 60, colors=["#00ff00"])), rig, rig.cal, code="1234")
    one.transport.set(one.show.grid.seconds_at(11), False, 0.0)
    return one


def settled(live, start=0.0):
    for n in range(40):
        live.frames(start + n / 40)
    return live.home.now


def test_the_live_loop_plays_them_and_the_operator_has_the_last_word(live):
    assert settled(live)["hue_1"] == (0.0, pytest.approx(FULL, abs=0.01), 0.0)
    live.op.set(master=0.0)
    assert sum(sum(v) for k, v in settled(live, 2.0).items() if k.startswith("hue")) < 0.02
    live.op.set(master=1.0)
    live.op.press("blackout", 5.0)
    for n in range(20):
        live.op.keepalive("blackout", 5.0 + n / 40)
        live.frames(5.0 + n / 40)
    assert sum(live.home.now["hue_1"]) < 0.02


def test_a_broken_home_part_only_means_they_follow(live, capsys):
    live.home_show.shine = lambda *a, **k: 1 / 0
    assert sum(settled(live)["hue_1"]) > 0                         # the stage's light
    assert capsys.readouterr().out.count("Światła domowe idą za sceną") == 1


def test_the_strips_get_their_part_through_home_assistant(rig):
    assert {lamp["home"] for lamp in LAMPS.values()} <= {l["key"] for l in LIGHTS}
    one = HaLights("http://127.0.0.1:1", "x", rig)
    stage, own = render(show(), rig, 5.0), {"podloga": (0.0, FULL, 0.0), "hexa": (1.0, 1.0, 1.0)}
    for n in range(200):
        one.see(stage, n / 40, own)
    assert one._now["light.przyklad_podloga"] == (pytest.approx(0, abs=0.01), pytest.approx(FULL, abs=0.02), pytest.approx(0, abs=0.01))
    one.ahead(lambda later: (stage, 0.47, own))
    assert one._known[0.0]["light.przyklad_podloga"] == pytest.approx((0.0, FULL, 0.0))
