"""Changes are saved at once; leaving a track you may keep them or go back to how it was before."""
import json

import pytest

from lightshow.analysis import Section, load_sections, track_slug
from lightshow.editor import EditorError
from lightshow.proposals import Library
from test_blocks import OTHER, PATH, ed, mine, record  # noqa: F401  (ed is a fixture)


def files(ed, path=PATH):
    folder, slug = ed.live.shows_dir, track_slug(path)
    read = lambda p: p.read_text(encoding="utf-8") if p.is_file() else None
    return read(folder / f"{slug}.json"), read(ed.live.analysis_dir / f"{slug}.sections.json")


def test_nothing_changed_nothing_to_ask(ed):
    assert ed.state(PATH)["changed"] is None and ed.changes() == []
    with pytest.raises(EditorError):
        ed.move_item(PATH, 0, 5, 4)
    assert ed.state(PATH)["changed"] is None
    with pytest.raises(EditorError, match="zmian"):
        ed.discard(PATH)
    ed.keep(PATH)                                                       # nothing to keep is fine


def test_discard_goes_back_to_before_the_first_change(ed):
    record(ed, "a", 33, 37, "Rec 2")
    ed.keep(PATH)
    kept, before = files(ed), mine(ed)
    assert ed.state(PATH)["changed"] is None
    record(ed, "s", 41, 45, "Rec 2"); ed.delete_item(PATH, len(ed.show(PATH).items) - 2)
    ed.set_sections(PATH, [Section("intro", 1, 33), Section("drop", 33, 107)])
    assert ed.state(PATH)["changed"] and [c["path"] for c in ed.changes()] == [PATH]
    ed.discard(PATH)
    assert files(ed) == kept and mine(ed) == before and ed.state(PATH)["changed"] is None and ed.changes() == []
    assert ed.state(PATH)["sections"][1]["start_bar"] != 33


def test_a_track_without_a_saved_show_is_again_without_one(ed):
    record(ed, "a", 33, 37, "Rec 2")
    ed.discard(PATH)
    assert files(ed) == (None, None) and mine(ed) == []


def test_undo_still_brings_back_what_was_thrown_away(ed):
    record(ed, "a", 33, 37, "Rec 2")
    thrown = mine(ed)
    ed.discard(PATH)
    ed.undo(PATH)
    assert mine(ed) == thrown and ed.state(PATH)["changed"]


def test_everything_undone_by_hand_asks_nothing(ed):
    record(ed, "a", 33, 37, "Rec 2"); ed.keep(PATH)
    ed.delete_item(PATH, len(ed.show(PATH).items) - 1)
    assert ed.state(PATH)["changed"]
    ed.undo(PATH)
    assert ed.state(PATH)["changed"] is None


def test_it_survives_closing_the_program_and_each_track_has_its_own(ed):
    from lightshow.editor import Editor
    record(ed, "a", 33, 37, "Rec 2"); record(ed, "a", 33, 37, "Rec 2", path=OTHER)
    ed.live.forget_track(PATH); ed.live.forget_track(OTHER)
    later = Editor(ed.live)
    assert {c["path"] for c in later.changes()} == {PATH, OTHER} and later.state(PATH)["changed"]["since"]
    later.keep(PATH)
    later.discard(OTHER)
    assert later.changes() == [] and len(mine(later)) == 1 and mine(later, OTHER) == []


def test_a_block_still_being_recorded_goes_with_the_rest(ed):
    ed.press(PATH, "a", 33, True, "Rec 2")
    ed.discard(PATH)
    ed.stop(PATH, 40)
    assert mine(ed) == [] and files(ed)[0] is None


def test_an_accepted_proposal_is_a_decision(ed):
    record(ed, "a", 33, 37, "Rec 2")
    lib = Library(ed.live.tracks, ed.live.shows_dir, ed.live.analysis_dir, ed.live.rig, ed.live.autoloops.bank)
    assert lib.propose(PATH, "techno", style="techno")["ok"]
    lib.accept(PATH); ed.live.forget_track(PATH)
    assert ed.changes() == [] and ed.state(PATH)["changed"] is None


def test_a_broken_note_never_blocks_the_editor(ed):
    record(ed, "a", 33, 37, "Rec 2")
    note = next((ed.live.shows_dir / "przed").iterdir())
    note.write_text("{", encoding="utf-8")
    assert ed.changes() == [] and ed.state(PATH)["changed"] is None
    record(ed, "s", 41, 45, "Rec 2")
    assert ed.state(PATH)["changed"]
