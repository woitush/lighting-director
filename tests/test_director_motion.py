import copy

import pytest

from lightshow.analysis import Section
from lightshow.editor import EditorError
from test_editor import PATH, ed, manual, rec


def test_linked_drops_use_a_shared_look_at_the_same_time_in_isolated_comparison(ed):
    sections = [Section("intro", 1, 9), Section("build", 9, 25), Section("drop", 25, 41),
                Section("break", 41, 65), Section("build", 65, 81), Section("drop", 81, 97),
                Section("outro", 97, 107)]
    ed.set_sections(PATH, sections)
    ed.set_style(PATH, "bigroom")
    rec(ed, "q", 27)
    ed.stop(PATH, 30)
    old_items = copy.deepcopy(ed.show(PATH).items)
    old_manual = copy.deepcopy(manual(ed))
    args = {"drops": [81, 25], "bar": 83.5}
    preview = ed.director_link(PATH, args)
    token = preview["token"]
    assert [occurrence["role"] for occurrence in preview["groups"][0]["occurrences"]] == ["first", "finale"]
    assert ed.show(PATH).items == old_items
    at = 26.75
    before = ed.director_preview(PATH, token, "before", at)
    after = ed.director_preview(PATH, token, "after", at)
    assert before["bar"] == after["bar"] == at and before["dmx"] != after["dmx"]
    assert ed.live.proposal_preview is None and ed.live.desk_path is None
    with pytest.raises(EditorError):
        ed.director_preview(PATH, token, "after", 107)
    ed.director_link(PATH, args | {"action": "apply", "token": token})
    assert ed.show(PATH).track["reprise_links"] == [[25, 81]]
    assert manual(ed) == old_manual
    with pytest.raises(EditorError, match="wygasł"):
        ed.director_preview(PATH, token, "after", at)
    ed.undo(PATH)
    assert ed.show(PATH).items == old_items
    ed.redo(PATH)
    ed.set_style(PATH, "disco")
    assert ed.show(PATH).track["reprise_links"] == [[25, 81]]
    ed.set_sections(PATH, [Section("groove", 1, 81), Section("drop", 81, 97), Section("outro", 97, 107)])
    assert not ed.show(PATH).track.get("reprise_links")
    assert manual(ed) == old_manual
