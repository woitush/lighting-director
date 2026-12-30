"""Light earlier or later, UV and smoke as blocks, lasers and UV in the automation, contrast."""
import copy
import json
import threading
import urllib.request

import pytest

from conftest import MOVE
from lightshow.analysis import Section
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import ACTIONS, Editor, EditorError
from lightshow.engine import render, to_dmx
from lightshow.generate import generate
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.presets import PLAIN
from lightshow.rig import Rig
from lightshow.show import FOG_MAX_SECONDS, Item, Show, load_show, validate

GRID = Grid(bpm=128.0, first_beat=0.0)
PATH = r"C:\Muzyka\proba.mp3"
SECTIONS = [Section("intro", 1, 17), Section("groove", 17, 33), Section("break", 33, 41), Section("build", 41, 49), Section("drop", 49, 65),
            Section("groove", 65, 81), Section("break", 81, 89), Section("build", 89, 97), Section("drop", 97, 113), Section("outro", 113, 129)]


@pytest.fixture
def rig():
    return Rig.load()


@pytest.fixture
def live(rig):
    one = Live(load_show(MOVE), rig, copy.deepcopy(rig.cal), code="1", autoloops=autoloop_bank())
    return one


def show(*items, **track):
    return Show({"path": PATH, "sections": [vars(s) for s in SECTIONS]} | track, GRID, list(items))


def mine(effect, a, b, **params):
    return Item("reczne", effect, a, b, params)


# ---- the light against the music
def test_the_light_can_come_earlier_or_later(live):
    grid = live.show.grid
    live.transport.set(grid.seconds_at(41) - 0.2, True, now=0.0)
    before = live.frames(0.0)[1]
    live.set_lead({"stage": 300})
    early = live.frames(0.0)[1]
    live.set_lead({"stage": 0})
    live.transport.set(grid.seconds_at(41) + 0.1, True, now=0.0)
    assert early == live.frames(0.0)[1] != before
    assert live._position(0.0) == pytest.approx(grid.seconds_at(41) + 0.1)         # the clock on the page stays the music's


def test_a_paused_track_shows_where_it_stands_whatever_the_lead(live):
    live.transport.set(60.0, False, now=0.0)
    was = live.frames(0.0)[1]
    live.set_lead({"stage": 400})
    assert live.frames(0.0)[1] == was


def test_the_lead_is_checked_and_kept(live, tmp_path):
    live.settings_path = tmp_path / "ustawienia.json"
    for bad in ({"stage": 900}, {"home": "x"}, {"nie": 1}, {"stage": True}):
        with pytest.raises(ValueError):
            live.set_lead(bad)
    live.set_lead({"stage": -40, "home": 150})
    other = Live(load_show(MOVE), live.rig, live.cal, code="1")
    other.settings_path = live.settings_path
    other.load_settings()
    assert other.lead == {"stage": -40, "home": 150}


def test_the_page_sets_the_lead(live):
    server = make_live_server(live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/live/lead"
    try:
        req = urllib.request.Request(base, json.dumps({"stage": 25}).encode(), {"Content-Type": "application/json"}, method="POST")
        assert json.loads(urllib.request.urlopen(req).read())["lead"]["stage"] == 25
        assert json.loads(urllib.request.urlopen(base).read())["lead"]["stage"] == 25
    finally:
        live.stop()
        server.shutdown()


# ---- UV and smoke as blocks
def test_a_uv_block_glows_by_itself_and_a_blackout_ends_it(rig):
    s = show(mine("uv", 10, 14, level=0.5), mine("blackout", 12, 13))
    assert render(s, rig, GRID.seconds_at(11))["par_rgbwauv_1"].uv == 0.5
    dmx = to_dmx(render(s, rig, GRID.seconds_at(11)), rig, rig.cal)
    assert dmx[rig.address("par_rgbwauv_1", "uv") - 1] == 128
    assert render(s, rig, GRID.seconds_at(12.5))["par_rgbwauv_1"].uv == 0
    assert render(s, rig, GRID.seconds_at(15))["par_rgbwauv_1"].uv == 0


def test_the_shows_uv_reaches_the_lamps_under_the_operator(live):
    live.show = show(mine("uv", 10, 14, level=1.0))
    live.transport.set(GRID.seconds_at(11), True, now=0.0)
    at = live.rig.address("par_rgbwauv_1", "uv") - 1
    assert live.frames(0.0)[1][at] == 255
    live.op.set(master=0.5)
    assert live.frames(0.0)[1][at] in (127, 128)
    live.op.press("blackout", 0.0)
    assert live.frames(0.01)[1][at] == 0


def test_a_smoke_block_smokes_only_while_the_music_plays(live):
    live.show = show(mine("fog", 10, 12, level=0.4))
    live.transport.set(GRID.seconds_at(11), True, now=0.0)
    assert live.frames(0.0)[1][190] == 102
    live.transport.set(GRID.seconds_at(11), False, now=0.0)
    assert live.frames(0.0)[1][190] == 0


def test_a_laser_of_the_show_goes_out_with_a_pause(live):
    live.show = show(mine("laser", 10, 12, laser="laser_green"))
    live.transport.set(GRID.seconds_at(11), True, now=0.0)
    assert any(live.frames(0.0)[1][160:168])
    live.transport.set(GRID.seconds_at(11), False, now=0.0)
    assert not any(live.frames(0.0)[1][160:168])


def test_smoke_blocks_have_limits(rig):
    long = FOG_MAX_SECONDS / GRID.seconds_per_bar
    assert not validate(show(mine("fog", 10, 10 + long, level=1.0)), rig)
    assert validate(show(mine("fog", 10, 10.5 + long, level=1.0)), rig)
    assert validate(show(mine("fog", 10, 14, level=1.0), mine("fog", 15, 17, level=1.0)), rig)          # no pause
    assert not validate(show(mine("fog", 10, 12, level=1.0), mine("fog", 18.1, 20, level=1.0)), rig)     # three times as long
    assert validate(show(mine("fog", 10, 12, level=0.0)), rig) and validate(show(mine("uv", 10, 12, level=2)), rig)


def test_uv_and_smoke_are_recorded_with_keys(live):
    from lightshow.vdj_db import Track
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(129), [], PATH)}
    ed = Editor(live)
    assert {ACTIONS[k]["effect"] for k in "lm"} == {"uv", "fog"}
    lane = next(l["name"] for l in ed.show(PATH).track["lanes"] if l["group"] == "fx")
    ed.press(PATH, "m", 20, True, lane)
    ed.press(PATH, "m", 21, False, lane)
    ed.press(PATH, "l", 30, True, lane)
    ed.press(PATH, "l", 44, False, lane)
    got = [(i.effect, i.start_bar, i.end_bar) for i in ed.show(PATH).items if i.layer == "reczne"]
    assert got == [("fog", 20, 21), ("uv", 30, 44)]


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch, request):
    if "live" in request.fixturenames:
        one = request.getfixturevalue("live")
        one.shows_dir, one.analysis_dir = tmp_path / "shows", tmp_path / "analysis"


# ---- the automation
def made(rig, style="bigroom", **more):
    return generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), style, **more)


@pytest.mark.parametrize("style", ["bigroom", "techno", "disco"])
def test_the_automation_uses_lasers_on_drops_and_uv_in_breaks(rig, style):
    s = made(rig, style)
    assert not validate(s, rig)
    kinds = lambda i: next(x.kind for x in SECTIONS if x.start_bar <= i.start_bar < x.end_bar)
    lasers = [i for i in s.items if i.effect == "laser"]
    assert {kinds(i) for i in lasers} == {"drop"} and {i.params["laser"] for i in lasers} == {"laser_green", "laser_rgb"}
    assert {i.start_bar for i in lasers} >= {49, 97}
    assert "break" in {kinds(i) for i in s.items if i.effect == "uv"}
    assert not any(i.effect == "fog" for i in s.items)                      # smoke only by the owner's hand


def test_without_an_approved_look_or_in_a_calm_style_there_are_no_lasers(rig):
    assert not any(i.effect == "laser" for i in made(rig, "cichy", specs={"cichy": PLAIN | {"base": "disco", "blink": "rare"}}).items)
    rig.cal = copy.deepcopy(rig.cal)
    rig.cal["lasers"]["approved"] = []
    assert not any(i.effect == "laser" for i in made(rig).items)


def test_more_laser_looks_take_turns(rig):
    cal = copy.deepcopy(rig.cal)
    second = copy.deepcopy(next(e for e in cal["lasers"]["approved"] if e["laser"] == "laser_green")) | {"name": "Fala"}
    second["channels"]["3"] = 77
    cal["lasers"]["approved"].append(second)
    rig.cal = cal
    s = made(rig)
    looks = [i.params.get("look") for i in s.items if i.effect == "laser" and i.params["laser"] == "laser_green"]
    assert {None, "Fala"} <= set(looks) or {"moje", "Fala"} <= set(looks)
    item = next(i for i in s.items if i.effect == "laser" and i.params.get("look") == "Fala")
    assert to_dmx(render(s, rig, GRID.seconds_at(item.start_bar) + 0.01), rig, cal)[162] == 77


def test_the_bar_before_a_drop_holds_its_breath(rig):
    s = made(rig)
    sums = lambda bar: sum(x.intensity for k, x in render(s, rig, GRID.seconds_at(bar)).items() if k.startswith(("par", "head")))
    assert sums(48.3) < 0.4 * sums(47.3) and sums(49.3) > 3 * sums(48.3)


def test_the_lasers_can_be_switched_off_for_the_evening(live):
    live.show = show(mine("laser", 10, 12, laser="laser_green"))
    live.transport.set(GRID.seconds_at(11), True, now=0.0)
    live.op.mute("lasers", True)
    sim, lamps = live.frames(0.0)
    assert not any(lamps[160:168]) and not any(sim[160:168])


# ---- contrast
def test_contrast_makes_quiet_parts_darker_and_leaves_the_drop(rig):
    def level(contrast, bar):
        s = made(rig)
        s.track["contrast"] = contrast
        f = render(s, rig, GRID.seconds_at(bar))
        return max(x.intensity for k, x in f.items() if k.startswith("par"))
    assert level(1.0, 36.5) < 0.6 * level(0.0, 36.5)
    assert level(1.0, 49.0) == pytest.approx(level(0.0, 49.0), abs=0.02)
    flat, plain = made(rig), made(rig)
    plain.track["contrast"] = 0.5
    assert render(flat, rig, GRID.seconds_at(36.5)) == render(plain, rig, GRID.seconds_at(36.5))   # half is what a show has by itself


def test_contrast_never_touches_the_owners_blocks(rig):
    block = mine("hit", 36, 37, fixtures=["cob_1"], level=0.5)
    s = made(rig)
    s.items.append(block)
    s.track["contrast"] = 1.0
    assert render(s, rig, GRID.seconds_at(36.5))["cob_1"].intensity == 0.5


def test_the_editor_keeps_the_contrast(live):
    from lightshow.vdj_db import Track
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(129), [], PATH)}
    ed = Editor(live)
    ed.show(PATH)
    ed.set_contrast(PATH, 0.8)
    assert ed.state(PATH)["contrast"] == 0.8
    ed.undo(PATH)
    assert ed.state(PATH)["contrast"] == 0.5
    with pytest.raises(EditorError):
        ed.set_contrast(PATH, 3)


def test_blocks_of_uv_and_smoke_from_the_page(live):
    from lightshow.vdj_db import Track
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(129), [], PATH)}
    ed = Editor(live)
    n = ed.add_fx(PATH, "fog", 20, 22)
    ed.set_fx(PATH, n, 0.4)
    item = ed.state(PATH)["items"][n]
    assert (item["effect"], item["level"], item["lane"], item["label"]) == ("fog", 0.4, "UV i dym", "dym")
    for bad in (("fog", 23, 24), ("fog", 60, 80), ("laser", 1, 2)):
        with pytest.raises(EditorError):
            ed.add_fx(PATH, *bad)
    with pytest.raises(EditorError):
        ed.set_fx(PATH, n, 0)
    ed.undo(PATH)
    assert ed.state(PATH)["items"][n]["level"] == 1.0


# ---- found in a review
def _editor(live):
    from lightshow.vdj_db import Track
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(129), [], PATH)}
    return Editor(live)


def test_undo_brings_back_the_parts_of_the_track_too(live):
    from lightshow.analysis import _manual_path
    ed = _editor(live)
    ed.show(PATH)
    file = _manual_path(live.analysis_dir, PATH)
    ed.set_sections(PATH, [Section("intro", 1, 33), Section("drop", 33, 129)])
    first = file.read_text(encoding="utf-8")
    ed.set_sections(PATH, [Section("intro", 1, 65), Section("drop", 65, 129)])
    ed.undo(PATH)
    assert file.read_text(encoding="utf-8") == first
    ed.undo(PATH)
    assert not file.exists()
    ed.redo(PATH)
    assert file.read_text(encoding="utf-8") == first


def test_a_refused_key_leaves_memory_and_file_alike(live):
    from lightshow.analysis import track_slug
    ed = _editor(live)
    ed.press(PATH, "m", 20, True, "UV i dym"); ed.press(PATH, "m", 21, False, "UV i dym")      # smoke: it needs its pause
    ed.press(PATH, "l", 21, True, "UV i dym")
    with pytest.raises(EditorError):
        ed.press(PATH, "m", 21.5, True, "UV i dym")
    saved = load_show(live.shows_dir / f"{track_slug(PATH)}.json")
    ends = lambda s: [i.end_bar for i in s.items if i.effect == "uv" and i.layer == "reczne"]
    assert ends(saved) == ends(ed.show(PATH)) == [21.5]
