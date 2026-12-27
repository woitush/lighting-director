"""The timeline's tools: scissors on a strobe and on the automation, cutting to the playhead, exact lengths, thin blocks."""
import pytest

from lightshow.editor import EditorError
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.rig import Rig
from lightshow.show import Item, Show, validate
from test_blocks import PATH, ed, mine, record  # noqa: F401  (ed is a fixture)
from test_undo_cut import picture


def spans(ed, ids):
    items = ed.state(PATH)["items"]
    return [(items[n]["start"], items[n]["end"]) for n in ids]


# ---------------------------------------------------------------- scissors
def test_scissors_cut_a_strobe_in_two(ed):
    n, m = record(ed, "c", 20, 21, "Rec 3"), record(ed, "a", 19, 24, "Rec 2")
    done = ed.split_items(PATH, [n], 20.25)
    assert done["skipped"] == 0 and spans(ed, done["ids"]) == [(20.25, 21)] and len(mine(ed)) == 3
    ed.undo(PATH)
    assert ed.state(PATH)["items"][n]["end"] == 21
    assert not validate(ed.show(PATH), ed.live.rig)


def test_scissors_cut_a_block_of_the_automation_without_changing_the_light(ed):
    show = ed.show(PATH)
    n = next(k for k, i in enumerate(show.items) if i.layer == "auto" and i.effect == "autoloop" and i.end_bar - i.start_bar >= 8)
    start, end = show.items[n].start_bar, show.items[n].end_bar
    show.items[n].params["ramp"] = [0.2, 1.0]
    bars = [start + k * (end - start) / 40 + 0.013 for k in range(40)]
    before = picture(ed, bars)
    done = ed.split_items(PATH, [n], start + 3)
    assert spans(ed, done["ids"]) == [(start + 3, end)] and ed.show(PATH).items[done["ids"][0]].layer == "auto"
    assert picture(ed, bars) == before


# ---------------------------------------------------------------- cutting off what is before or after a bar
def test_trim_cuts_off_the_beginning_or_the_end_and_the_rest_plays_as_it_did(ed):
    n, m = record(ed, "a", 33, 41, "Rec 2"), record(ed, "u", 35, 40, "Rec 1")
    f = ed.add_fade(PATH, 33, 41, 1.0, 0.2)
    rest = [37 + k * 0.2 for k in range(20)]
    before = picture(ed, rest)
    assert ed.trim_items(PATH, [n, m, f], 37, "start") == {"ids": [n, m, f], "skipped": 0, "why": ""}
    assert spans(ed, [n, m, f]) == [(37, 41), (37, 40), (37, 41)]
    assert picture(ed, rest) == before
    ed.trim_items(PATH, [n, f], 39, "end")
    assert spans(ed, [n, f]) == [(37, 39), (37, 39)]
    fade = ed.state(PATH)["items"][f]
    assert (fade["from"], round(fade["to"], 6)) == (0.6, 0.4)
    ed.undo(PATH); ed.undo(PATH)                                         # one step each
    assert spans(ed, [n, m, f]) == [(33, 41), (35, 40), (33, 41)]


def test_trim_without_a_selection_takes_every_block_of_yours_there(ed):
    n, m, far = record(ed, "a", 33, 41, "Rec 2"), record(ed, "u", 35, 40, "Rec 1"), record(ed, "q", 60, 64, "Rec 1")
    ed.trim_items(PATH, None, 37, "end")
    assert spans(ed, [n, m, far]) == [(33, 37), (35, 37), (60, 64)]


def test_trim_says_why_it_cannot(ed):
    n = record(ed, "a", 33, 41, "Rec 2")
    steps = len(ed.history[PATH])
    for at in (33, 41, 50, 40.999):
        with pytest.raises(EditorError, match="klocka"):
            ed.trim_items(PATH, [n], at, "start")
    with pytest.raises(EditorError, match="klocka"):
        ed.trim_items(PATH, None, 50, "end")
    for side in (None, "middle"):
        with pytest.raises(EditorError):
            ed.trim_items(PATH, [n], 36, side)
    assert len(ed.history[PATH]) == steps and spans(ed, [n]) == [(33, 41)]


# ---------------------------------------------------------------- an exact length
def test_the_length_of_several_blocks_at_once(ed):
    a, b = record(ed, "z", 33, 33.25, "Rec 3"), record(ed, "z", 34, 34.5, "Rec 3")
    ed.set_length(PATH, [a, b], 1 / 32)
    assert spans(ed, [a, b]) == [(33, 33 + 1 / 32), (34, 34 + 1 / 32)]
    ed.undo(PATH)
    assert spans(ed, [a, b]) == [(33, 33.25), (34, 34.5)]
    for bad in (1 / 128, 0, -1, None, "x", 1e9):
        with pytest.raises(EditorError):
            ed.set_length(PATH, [a, b], bad)
    assert spans(ed, [a, b]) == [(33, 33.25), (34, 34.5)]


# ---------------------------------------------------------------- thin blocks
def test_the_thinnest_block_is_a_sixty_fourth_of_a_bar(ed):
    n = record(ed, "z", 33, 33.5, "Rec 3")
    ed.move_item(PATH, n, 33, 33 + 1 / 64)
    with pytest.raises(EditorError, match="1/64"):
        ed.move_item(PATH, n, 33, 33 + 1 / 100)
    assert len(ed.split_items(PATH, [record(ed, "z", 40, 40.0625, "Rec 3")], 40 + 1 / 32)["ids"]) == 1


@pytest.mark.parametrize("bpm", [90, 128, 150, 174, 200])
def test_a_flash_shorter_than_a_frame_is_never_missed(bpm):
    """The lamps get 40 frames a second; at a fast tempo 1/64 of a bar is shorter than one of them."""
    rig = Rig.load()
    flash = Item("reczne", "hit", 5, 5 + 1 / 64, {"fixtures": ["cob_1"], "level": 1.0, "color": "#ffffff"})
    show = Show({"path": "x.mp3"}, Grid(bpm, 0.0), [flash])
    start = show.grid.seconds_at(5)
    for shift in range(25):                                              # wherever the frames happen to fall
        lit = sum(render(show, rig, start - 0.1 + shift / 1000 + k / 40)["cob_1"].intensity > 0 for k in range(12))
        assert 1 <= lit <= 2 + (240 / bpm / 64 > 0.03), (bpm, shift, lit)
