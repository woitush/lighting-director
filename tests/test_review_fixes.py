"""Fixes from the independent review of G1-G5: safety of held keys, bad shows never stop the lights."""
import json

import pytest

from conftest import MOVE
from lightshow.analysis import Section, sections_for, track_slug
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import ACTIONS, Editor, EditorError
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import HOLD_SECONDS, Item, Show, load_show, save_show
from lightshow.vdj_db import Track
from lightshow.vdj_follow import Follower

PATH = r"H:\Pietro - NOKTURN (Extended).mp3"
GRID = Grid(bpm=128.0, first_beat=0.0)


@pytest.fixture
def live(tmp_path):
    rig = Rig.load()
    lv = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    lv.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(107), [(GRID.seconds_at(49), GRID.seconds_at(65))], PATH)}
    lv.shows_dir, lv.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    lv.follower, lv.source = Follower(lv.show.track["path"]), "vdj"
    return lv


def strobes(show):
    return [i for i in show.items if i.effect == "strobe"]


# ---- 1. held keys
def test_held_strobe_is_capped_while_held_and_saved_capped(live, tmp_path):
    ed = Editor(live)
    ed.press(PATH, "c", 30, True, lane="Rec 3")
    (item,) = [i for i in strobes(ed.show(PATH)) if i.layer == "reczne"]
    assert GRID.seconds_at(item.end_bar) - GRID.seconds_at(item.start_bar) <= HOLD_SECONDS + 1e-9
    saved = load_show(tmp_path / "shows" / f"{track_slug(PATH)}.json")
    assert all(GRID.seconds_at(i.end_bar) - GRID.seconds_at(i.start_bar) <= HOLD_SECONDS + 1e-9 for i in strobes(saved))
    ed.press(PATH, "c", 60, False, lane="Rec 3")                     # released much later: the longest hold
    assert GRID.seconds_at(item.end_bar) - GRID.seconds_at(item.start_bar) <= HOLD_SECONDS + 1e-9


def test_a_strobe_key_right_after_another_strobe_is_recorded(live):
    ed = Editor(live)
    ed.press(PATH, "c", 30, True, lane="Rec 3"); ed.press(PATH, "c", 30.25, False, lane="Rec 3")
    ed.press(PATH, "c", 30.5, True, lane="Rec 3"); ed.press(PATH, "c", 31, False, lane="Rec 3")
    assert [(i.start_bar, i.end_bar) for i in strobes(ed.show(PATH)) if i.layer == "reczne"] == [(30, 30.25), (30.5, 31)]


def test_other_held_keys_are_capped_too(live):
    ed = Editor(live)
    item = ed.press(PATH, "v", 30, True, lane="Rec 3")                # blackout
    assert (item.end_bar - item.start_bar) * GRID.seconds_per_bar <= HOLD_SECONDS + 1e-9


def test_stop_closes_every_lane_even_when_one_fails(live):
    ed = Editor(live)
    ed.press(PATH, "a", 20, True, lane="Rec 2")
    ed.press(PATH, "q", 20, True, lane="Rec 1")
    ed.stop(PATH, 28)
    assert all(i.end_bar <= 28 for i in ed.show(PATH).items if i.layer == "reczne")


# ---- 2/5. proposals
def test_proposal_items_must_run_and_only_safe_effects_are_allowed(live):
    lib = live.library()
    assert not lib.propose(PATH, items=[{"effect": "hit", "start_bar": 10, "end_bar": 11, "params": {}}])["ok"]
    assert not lib.propose(PATH, items=[{"effect": "hit", "start_bar": 10, "end_bar": 11,
                                         "params": {"fixtures": ["cob_1"], "color": "zielony"}}])["ok"]
    assert not lib.propose(PATH, items=[{"effect": "laser", "start_bar": 10, "end_bar": 11,
                                         "params": {"laser": "laser_green"}}])["ok"]
    assert not lib.propose(PATH, items=[{"effect": "palette", "start_bar": 10, "end_bar": 11,
                                         "params": {"palette": "Ice Blue", "only": ["nonexistent"]}}])["ok"]
    assert lib.proposal(PATH) is None


# ---- 3. a broken show never stops the lights
def test_corrupt_saved_show_falls_back_and_frames_keep_running(live, tmp_path):
    target = tmp_path / "shows" / f"{track_slug(PATH)}.json"
    target.parent.mkdir(parents=True)
    target.write_text("{ half written", encoding="utf-8")
    live.follower.path = PATH
    live.transport.set(GRID.seconds_at(66), True, live.clock())
    live.frames(live.clock())                                         # must not raise
    assert "nie da się" in json.loads(live.event(live.clock(), None))["note"]


def test_show_that_fails_while_rendering_is_dropped_not_fatal(live, tmp_path):
    bad = Show({"path": PATH}, GRID, [Item("reczne", "hit", 1, 200, {})])     # no fixtures: raises in the effect
    save_show(bad, tmp_path / "shows" / f"{track_slug(PATH)}.json")
    live.follower.path = PATH
    live.transport.set(GRID.seconds_at(10), True, live.clock())
    live.frames(live.clock())
    live.frames(live.clock())


def test_saving_is_atomic(tmp_path):
    show = Show({"path": PATH}, GRID, [])
    save_show(show, tmp_path / "a.json")
    assert [p.name for p in tmp_path.iterdir()] == ["a.json"]


# ---- 4. sections with absurd bounds
@pytest.mark.parametrize("sections", [
    [Section("groove", 1, 2_000_000_000)],
    [Section("intro", 0, 10)],
    [Section("intro", 1, 20), Section("drop", 10, 30)],               # overlapping
])
def test_bad_sections_are_refused(live, sections):
    with pytest.raises(EditorError):
        Editor(live).set_sections(PATH, sections)
    assert not live.library().propose(PATH, sections=[s.__dict__ for s in sections])["ok"]


def test_very_short_track_has_sections_from_bar_one():
    s = sections_for(Track(GRID, 0.0, []))
    assert s and all(x.start_bar >= 1 and x.end_bar > x.start_bar for x in s)


# ---- 6. regenerating keeps the strobe gap against your own strobes
def test_regenerate_does_not_put_an_auto_strobe_next_to_yours(live):
    ed = Editor(live)
    ed.press(PATH, "c", 62, True, lane="Rec 3"); ed.press(PATH, "c", 62.25, False, lane="Rec 3")
    ed.set_style(PATH, "techno")
    from lightshow.show import validate
    assert validate(ed.show(PATH), live.rig) == []


# ---- 7. a stale proposal cannot silently overwrite newer work
def test_accepting_a_proposal_made_before_your_latest_edit_is_refused(live, tmp_path):
    ed = Editor(live)
    lib = live.library()
    assert lib.propose(PATH, style="techno")["ok"]
    ed.press(PATH, "a", 20, True, lane="Rec 2"); ed.stop(PATH, 24)          # you edit after the proposal
    with pytest.raises(ValueError):
        lib.accept(PATH)
    assert lib.proposal(PATH) is not None


def test_accept_keeps_a_backup_of_your_show(live, tmp_path):
    ed = Editor(live)
    ed.press(PATH, "a", 20, True, lane="Rec 2"); ed.stop(PATH, 24)
    lib = live.library()
    assert lib.propose(PATH, style="disco")["ok"]
    lib.accept(PATH)
    assert (tmp_path / "shows" / f"{track_slug(PATH)}.bak.json").is_file()


# ---- 8/9. caches and track identity
def test_preview_sees_a_newer_proposal_file(live):
    lib = live.library()
    lib.propose(PATH, style="techno", note="1")
    live.proposal_preview = PATH
    assert live._track_show(PATH).track["style"] == "techno"
    import os, time
    lib.propose(PATH, style="disco", note="2")
    target = lib._proposal(PATH)
    os.utime(target, (time.time() + 5, time.time() + 5))
    assert live._track_show(PATH).track["style"] == "disco"


def test_cut_path_from_virtualdj_finds_the_same_saved_show(live, tmp_path):
    long_path = "H:\\" + "x" * 140 + ".mp3"
    live.tracks[long_path.lower()] = Track(GRID, GRID.seconds_at(107), [], long_path)
    mine = Show({"path": long_path, "style": "mine"}, GRID, [])
    save_show(mine, tmp_path / "shows" / f"{track_slug(long_path)}.json")
    assert live._track_show(long_path[:120]).track["style"] == "mine"


def test_your_strobe_near_an_automatic_one_leaves_it_alone(live):
    ed = Editor(live)
    auto_before = [(i.start_bar, i.end_bar) for i in strobes(ed.show(PATH)) if i.layer == "auto"]
    assert (64.75, 65) in auto_before
    ed.press(PATH, "c", 62, True, lane="Rec 3")
    assert [(i.start_bar, i.end_bar) for i in strobes(ed.show(PATH)) if i.layer == "auto"] == auto_before
