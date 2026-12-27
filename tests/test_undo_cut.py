"""Ponów, taking back a whole recording at once, and cutting blocks where the playhead stands."""
import pytest

from lightshow.editor import UNDO_DEPTH, EditorError
from lightshow.engine import render
from lightshow.show import Item
from test_blocks import OTHER, PATH, ed, mine, record  # noqa: F401  (ed is a fixture)


def take(ed, keys, name, start=33.0, lane="Rec 2"):
    """A recording: one key a bar, then the end."""
    for n, key in enumerate(keys):
        ed.press(PATH, key, start + n, True, lane, take=name)
    ed.stop(PATH, start + len(keys))


# ---------------------------------------------------------------- Ponów
def test_redo_brings_back_what_undo_took(ed):
    n = record(ed, "a", 33, 37, "Rec 2")
    one = mine(ed)
    ed.move_item(PATH, n, 41, 45)
    two = mine(ed)
    assert not ed.state(PATH)["can_redo"]
    ed.undo(PATH); assert mine(ed) == one and ed.state(PATH)["can_redo"]
    ed.undo(PATH); assert mine(ed) == []
    ed.redo(PATH); assert mine(ed) == one
    ed.redo(PATH); assert mine(ed) == two and not ed.state(PATH)["can_redo"]
    with pytest.raises(EditorError, match="ponowić"):
        ed.redo(PATH)
    ed.undo(PATH); assert mine(ed) == one


def test_a_new_change_forgets_the_undone_one_but_a_refused_change_does_not(ed):
    n = record(ed, "a", 33, 37, "Rec 2")
    ed.move_item(PATH, n, 41, 45)
    ed.undo(PATH)
    ed.show(PATH).items.append(Item("reczne", "fog", 60, 61, {"level": 1.0, "lane": "Rec 3"}))
    ed.show(PATH).items.append(Item("reczne", "fog", 80, 81, {"level": 1.0, "lane": "Rec 3"}))
    with pytest.raises(EditorError, match="dym"):
        ed.move_item(PATH, len(ed.show(PATH).items) - 1, 61.5, 62.5)
    assert ed.state(PATH)["can_redo"]
    ed.delete_item(PATH, n)
    assert not ed.state(PATH)["can_redo"]


def test_each_track_has_its_own_undone_changes(ed):
    record(ed, "a", 33, 37, "Rec 2")
    ed.undo(PATH)
    record(ed, "a", 33, 37, "Rec 2", path=OTHER)
    assert ed.state(PATH)["can_redo"] and not ed.state(OTHER)["can_redo"]


# ---------------------------------------------------------------- the whole recording
def test_a_whole_recording_goes_and_comes_back_in_one_step(ed):
    record(ed, "q", 20, 24, "Rec 1")
    before = mine(ed)
    take(ed, "asdf", "t1")
    recorded = mine(ed)
    assert len(recorded) == 5 and ed.state(PATH)["undo_take"]
    ed.undo(PATH, take=True)
    assert mine(ed) == before and ed.state(PATH)["recording"] == []
    ed.redo(PATH)
    assert mine(ed) == recorded
    ed.undo(PATH)                                                       # one step now, both ways
    assert mine(ed) == before


def test_one_recording_at_a_time_and_only_while_it_is_the_last_thing_done(ed):
    take(ed, "as", "t1")
    first = mine(ed)
    take(ed, "df", "t2", start=49.0)
    ed.undo(PATH, take=True)
    assert mine(ed) == first and ed.state(PATH)["undo_take"]
    ed.delete_item(PATH, len(ed.show(PATH).items) - 1)
    assert not ed.state(PATH)["undo_take"]
    with pytest.raises(EditorError, match="nagran"):
        ed.undo(PATH, take=True)


def test_a_single_key_needs_no_button_of_its_own(ed):
    take(ed, "a", "t1")
    assert not ed.state(PATH)["undo_take"]


def test_a_recording_longer_than_the_memory_still_goes_as_a_whole(ed):
    record(ed, "q", 20, 24, "Rec 1")
    before = mine(ed)
    for n in range(UNDO_DEPTH + 20):
        ed.press(PATH, "as"[n % 2], 25 + n / 2, True, "Rec 2", take="long")
    ed.stop(PATH, 25 + (UNDO_DEPTH + 20) / 2)
    assert len(ed.history[PATH]) <= UNDO_DEPTH
    ed.undo(PATH, take=True)
    assert mine(ed) == before


# ---------------------------------------------------------------- cutting
def picture(ed, bars):
    show = ed.show(PATH)
    return [{k: (round(f.intensity, 6), f.color, f.target) for k, f in render(show, ed.live.rig, show.grid.seconds_at(b)).items()} for b in bars]


def test_a_cut_makes_two_blocks_and_changes_no_light(ed):
    n, m = record(ed, "a", 33, 41, "Rec 2"), record(ed, "u", 34, 40, "Rec 1")
    f = ed.add_fade(PATH, 33, 41, 1.0, 0.2)
    bars = [32.9 + k * 0.23 for k in range(38)]
    before = picture(ed, bars)
    done = ed.split_items(PATH, None, 36)
    assert len(done["ids"]) == 3 and done["skipped"] == 0
    assert picture(ed, bars) == before
    items = ed.state(PATH)["items"]
    assert [(items[k]["start"], items[k]["end"]) for k in (n, m, f)] == [(33, 36), (34, 36), (33, 36)]
    assert sorted((items[k]["start"], items[k]["end"]) for k in done["ids"]) == [(36, 40), (36, 41), (36, 41)]
    halves = [items[f]] + [items[k] for k in done["ids"] if items[k]["effect"] == "fade"]
    assert [(h["from"], h["to"]) for h in halves] == [(1.0, 0.7), (0.7, 0.2)]
    ed.undo(PATH)
    assert len(mine(ed)) == 3


def test_only_the_selected_blocks_are_cut(ed):
    n, m = record(ed, "a", 33, 41, "Rec 2"), record(ed, "u", 34, 40, "Rec 1")
    assert len(ed.split_items(PATH, [m], 36)["ids"]) == 1 and len(mine(ed)) == 3
    assert ed.state(PATH)["items"][n]["end"] == 41


def test_a_block_under_another_is_not_cut_there(ed):
    """The later start wins, so the second half would come out on top and change the lights."""
    n = record(ed, "a", 33, 41, "Rec 2")
    ed.show(PATH).items.append(Item("reczne", "palette", 35, 38, dict(ed.show(PATH).items[n].params)))
    with pytest.raises(EditorError, match="leży"):
        ed.split_items(PATH, [n], 36)
    assert len(ed.split_items(PATH, None, 36)["ids"]) == 1              # the visible one is cut
    assert len(ed.split_items(PATH, [n], 39)["ids"]) == 1               # and this one beside it


def test_what_cannot_be_cut_says_why(ed):
    n = record(ed, "a", 33, 41, "Rec 2")
    count, steps = len(mine(ed)), len(ed.history[PATH])
    for at in (33, 41, 50, 33.001):                                      # an edge, outside, too thin a slice
        with pytest.raises(EditorError, match="klocka"):
            ed.split_items(PATH, [n], at)
    for at in (None, "x", float("nan"), True):
        with pytest.raises(EditorError):
            ed.split_items(PATH, [n], at)
    assert len(mine(ed)) == count and len(ed.history[PATH]) == steps


def test_a_block_being_recorded_is_not_cut(ed):
    ed.press(PATH, "a", 33, True, "Rec 2")
    with pytest.raises(EditorError, match="nagrywa"):
        ed.split_items(PATH, None, 36)
