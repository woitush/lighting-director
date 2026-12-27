"""Minutes of their file wherever a bar goes: they say „1:32”, the program works in bars."""
import pytest

from lightshow.grid import Grid
from lightshow.minutes import clock, in_bars
from test_mcp import GRID, PATH, ask, item, lib  # noqa: F401  (fixtures)

LATE = Grid(bpm=120.0, first_beat=10.0)            # a bar lasts 2 s, bar 1 starts at 0:10


def test_a_time_is_written_like_on_the_players_clock():
    assert [clock(s) for s in (0, 9.96, 59.4, 60, 92.5, 3725)] == ["0:00", "0:09", "0:59", "1:00", "1:32", "62:05"]


@pytest.mark.parametrize("given,step,bar", [("0:10", 1, 1), ("1:10", 1, 31), ("1:10.6", 0.25, 31.25), ("1:11.2", 1, 32), ("01:10", 1, 31), (31, 1, 31), ("31", 1, "31")])
def test_a_time_becomes_the_nearest_beat_or_bar(given, step, bar):
    assert in_bars(LATE, given, step) == bar


def test_the_second_the_editor_shows_is_enough_to_find_the_bar():
    for bpm in (64.5, 100, 128, 150, 174):
        grid = Grid(bpm=bpm, first_beat=0.37)
        assert [in_bars(grid, clock(grid.seconds_at(bar)), 1) for bar in range(1, 90, 4)] == list(range(1, 90, 4))


@pytest.mark.parametrize("wrong", ["1:75", "x:10", "1:2:3:4", ":30", "1:"])
def test_a_time_that_is_none_is_refused(wrong):
    with pytest.raises(ValueError, match="m:ss"):
        in_bars(LATE, wrong, 1)


def test_before_the_first_counted_bar_nothing_can_be_placed():
    with pytest.raises(ValueError, match="0:10"):
        in_bars(LATE, "0:04", 1)
    assert in_bars(LATE, "0:09.5", 1) == 1                                     # a hair before the first beat is the first beat


def test_a_track_is_described_in_minutes_too(ask):
    got = ask("describe_track", path=PATH)
    brk = next(s for s in got["sections"] if s["kind"] == "break")
    assert brk["start_bar"] == 33 and brk["time"] == "0:51-1:29"
    assert got["minutes"] == {"bar_1_at_s": 0.0, "seconds_per_bar": 1.6} and got["length"] == "2:38"


def test_a_proposal_takes_minutes_and_says_where_they_landed(ask, lib):
    got = ask("propose_show", path=PATH, note="x",
              items=[item("fade", "0:51", "1:16.8", **{"from": 1, "to": 0.3}), item("hit", "1:42.4", "1:42.5", fixtures=["cobs"])],
              style_blocks=[{"style": "techno", "start_bar": "0:51.2", "end_bar": "1:42.4"}])
    assert got["ok"], got
    mine = {i.effect: (i.start_bar, i.end_bar) for i in lib.proposal_show(PATH).items if i.params.get("by") == "agent"}
    assert mine == {"fade": (33, 49), "hit": (65, 65.25)}
    assert lib.proposal_show(PATH).track["style_blocks"] == [{"style": "techno", "start_bar": 33, "end_bar": 65}]
    assert {"time": "0:51", "bar": 33} in got["placed"] and {"time": "1:42.4", "bar": 65} in got["placed"]
    assert any(d["time"] == "1:42" for d in got["check"]["drops"])


def test_sections_in_minutes_stay_without_gaps(ask, lib):
    got = ask("propose_show", path=PATH, note="x", sections=[
        {"kind": "intro", "start_bar": 1, "end_bar": "0:51"}, {"kind": "break", "start_bar": "0:51", "end_bar": "1:42"},
        {"kind": "drop", "start_bar": "1:42", "end_bar": 100}])
    assert got["ok"], got
    assert [(s["start_bar"], s["end_bar"]) for s in lib.proposal_show(PATH).track["sections"]] == [(1, 33), (33, 65), (65, 100)]


def test_a_loop_at_a_minute_is_the_one_that_plays_then(ask, lib):
    starts = [s for p in ask("describe_track", path=PATH)["sections"] for s in p["loop_starts"]]
    start = next(s for s in starts if s >= 65)
    got = ask("propose_show", path=PATH, note="x", loops=[{"start_bar": clock(GRID.seconds_at(start + 2)), "loop": "Deep Red Calm"}])
    assert got["ok"], got
    assert next(i for i in lib.proposal_show(PATH).items if i.effect == "autoloop" and i.start_bar == start).params["loop"]["name"] == "Deep Red Calm"
    assert got["placed"][0]["bar"] == start


def test_a_wrong_minute_is_explained(ask):
    got = ask("propose_show", path=PATH, note="x", items=[item("hit", "1:99", "2:00", fixtures=["cobs"])])
    assert not got["ok"] and "m:ss" in got["errors"][0]
    late = ask("propose_show", path=PATH, note="x", items=[item("hit", "9:00", "9:01", fixtures=["cobs"])])
    assert not late["ok"] and "9:00" in late["errors"][0]


# ---- a show after a film
def test_the_guide_for_a_film_is_there_when_asked_for(ask):
    film = ask("guide", topic="film")["guide"]
    assert 150 < len(film.split()) < 550 and film != ask("guide")["guide"]
    for word in ("minute", "drop", "laser", "smoke", "contrast", "guess"):
        assert word in film.lower()
    assert "film" in ask("guide")["guide"] and "1:32" in ask("guide")["guide"]
    assert "ERROR" in ask("guide", topic="karaoke")


def test_the_tools_say_that_a_time_may_stand_for_a_bar():
    from lightshow.mcp_server import TOOLS
    fields = next(t for t in TOOLS if t["name"] == "propose_show")["inputSchema"]["properties"]
    for name in ("sections", "loops", "items", "style_blocks"):
        assert "string" in fields[name]["items"]["properties"]["start_bar"]["type"], name
