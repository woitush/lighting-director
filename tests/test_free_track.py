"""Any track VirtualDJ plays (not the show's own) gets autoloops on its own beat grid."""
import json

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.vdj_follow import Follower

OTHER = r"H:\Pietro - NOKTURN (Extended).mp3"


def make_live(grids=None):
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank(), grids=grids)
    live.follower = Follower(live.show.track["path"])
    live.source = "vdj"
    return live


def play(live, path, seconds, now=0.0):
    live.follower.path = path
    live.transport.set(seconds, True, now)


def test_bars_follow_the_playing_tracks_own_grid():
    live = make_live({OTHER.lower(): Grid(bpm=128.0, first_beat=0.5)})
    play(live, OTHER, 10.5)
    assert live._looks_bar(10.5, 0.0) == pytest.approx(1 + 10.0 / (4 * 60 / 128))


def test_autoloops_start_by_themselves_on_another_track():
    live = make_live({OTHER.lower(): Grid(bpm=128.0, first_beat=0.5)})
    assert not live.autoloops.on
    play(live, OTHER, 10.5)
    live.frames(0.0)
    event = json.loads(live.event(0.0, None))
    assert event["autoloop"]["on"]
    assert event["track"] == {"name": "Pietro - NOKTURN (Extended).mp3", "bpm": 128.0, "grid": True, "show": False,
                              "generated": False, "style": None, "section": None}


def test_stopping_autoloops_keeps_them_off_until_the_track_changes():
    live = make_live()
    play(live, OTHER, 10.0)
    live.frames(0.0)
    live.autoloops.stop()
    live.frames(0.1)
    assert not live.autoloops.on
    play(live, r"H:\Next.mp3", 3.0, 0.2)
    live.frames(0.2)
    assert live.autoloops.on


def test_track_missing_from_the_database_uses_the_deck_tempo_and_says_so():
    live = make_live({})
    play(live, OTHER, 10.0)
    live.follower.feed.decks[1].bpm = 124.0
    live.follower.feed.decks[1].path = OTHER
    track = json.loads(live.event(0.0, None))["track"]
    assert track["bpm"] == 124.0 and track["grid"] is False


def test_show_track_keeps_its_own_show():
    live = make_live()
    play(live, live.show.track["path"], 10.0)
    live.frames(0.0)
    assert not live.autoloops.on
    assert json.loads(live.event(0.0, None))["track"]["show"] is True


# ---- G2: a generated show for any track the database knows

from lightshow.vdj_db import Track


def make_generated(tmp_path):
    grid = Grid(bpm=128.0, first_beat=0.0)
    t = Track(grid=grid, length_s=grid.seconds_at(107), breaks=[(grid.seconds_at(49), grid.seconds_at(65))])
    live = make_live()
    live.tracks = {OTHER.lower(): t}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    return live, grid


def test_a_known_track_plays_its_generated_show_not_the_autoloops(tmp_path):
    live, grid = make_generated(tmp_path)
    play(live, OTHER, grid.seconds_at(66))
    live.frames(0.0)
    assert not live.autoloops.on
    track = json.loads(live.event(0.0, None))["track"]
    assert track["generated"] is True and track["section"] == "drop" and track["style"] == "bigroom"


def test_a_saved_show_for_the_track_wins_over_generating(tmp_path):
    from lightshow.analysis import track_slug
    from lightshow.show import Item, Show, save_show
    live, grid = make_generated(tmp_path)
    mine = Show(track={"path": OTHER, "style": "mine"}, grid=grid,
                items=[Item("reczne", "hit", 1, 200, {"fixtures": ["cob_1"], "color": "#ff0000"})])
    save_show(mine, live.shows_dir / f"{track_slug(OTHER)}.json")
    play(live, OTHER, grid.seconds_at(10))
    live.frames(0.0)
    assert json.loads(live.event(0.0, None))["track"]["style"] == "mine"


def test_an_autoloop_picked_by_hand_still_wins(tmp_path):
    live, grid = make_generated(tmp_path)
    play(live, OTHER, grid.seconds_at(66))
    live.frames(0.0)
    live.autoloops.play("smooth", 0)
    assert live.autoloops.current(66.0) == ("smooth", 0)
