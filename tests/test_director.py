import copy

import pytest

from test_editor import PATH, ed, manual, rec
from lightshow.analysis import Section, track_slug
from lightshow.director import scope_at
from lightshow.editor import EditorError
from lightshow.effects import HEADS
from lightshow.engine import render
from lightshow.show import Item, load_show


def frame(ed, show, bar):
    return render(show, ed.live.rig, show.grid.seconds_at(bar))


def known_sections(ed):
    ed.set_sections(PATH, [Section("intro", 1, 9), Section("build", 9, 25), Section("drop", 25, 41),
                           Section("break", 41, 65), Section("groove", 65, 81), Section("outro", 81, 107)])


def test_pin_preserves_only_requested_group_after_full_regeneration(ed):
    known_sections(ed)
    ed.set_style(PATH, "bigroom")
    before = copy.deepcopy(ed.show(PATH))
    ed.director_pin(PATH, {"start": 10.25, "end": 18.5, "group": "heads"})
    ed.set_style(PATH, "disco")
    after = ed.show(PATH)
    for bar in (10.25, 14.5, 18.375):
        a, b = frame(ed, before, bar), frame(ed, after, bar)
        assert all(a[k] == b[k] for k in HEADS)
    assert frame(ed, before, 9.5) != frame(ed, after, 9.5)
    assert after.track["director_pins"] == [{"start": 10.25, "end": 18.5, "group": "heads"}]


def test_head_variant_only_changes_selected_range_and_never_undoes_manual_blocks(ed):
    known_sections(ed)
    ed.set_style(PATH, "bigroom")
    rec(ed, "q", 14)
    ed.stop(PATH, 16)
    pinned = {"start": 16.25, "end": 17, "group": "heads"}
    ed.director_pin(PATH, pinned)
    show = ed.show(PATH)
    before = copy.deepcopy(show)
    old_manual = copy.deepcopy(manual(ed))
    request = {"start": 13.25, "end": 19, "style": "disco", "group": "heads", "bar": 13.5}
    preview = ed.director_variant(PATH, request)
    assert preview["before"]["dmx"] != preview["after"]["dmx"]
    assert ed.show(PATH).items == before.items
    with pytest.raises(EditorError, match="świeży podgląd"):
        ed.director_variant(PATH, request | {"action": "apply", "token": "stale"})
    ed.director_variant(PATH, request | {"action": "apply", "token": preview["token"]})
    after = ed.show(PATH)
    assert after.track["style"] == before.track["style"]
    assert manual(ed) == old_manual
    for bar in (12.9, 19.0, 25.3):
        assert frame(ed, before, bar) == frame(ed, after, bar)
    for bar in (13.5, 15, 16.5, 18.5):
        a, b = frame(ed, before, bar), frame(ed, after, bar)
        assert all(a[k] == b[k] for k in a if k not in HEADS)
    assert frame(ed, before, 16.5) == frame(ed, after, 16.5)
    ed.undo(PATH)
    assert ed.show(PATH).items == before.items


def test_move_drop_clears_old_hit_and_preserves_outside_render(ed):
    known_sections(ed)
    ed.set_style(PATH, "bigroom")
    ed.set_dynamics(PATH, False)
    ed.show(PATH).items.append(Item("reczne", "laser", 26, 27, {"laser": "laser_green", "lane": "Laser"}))
    before = copy.deepcopy(ed.show(PATH))
    assert any(i.effect == "hit" and i.start_bar == 25 for i in before.items)
    request = {"start": 28.9, "old_start": 25, "length": 12, "before": .75, "after": 2, "bar": 29.01}
    preview = ed.director_drop(PATH, request)
    assert preview["start"] == 29
    ed.director_drop(PATH, request | {"action": "apply", "token": preview["token"]})
    after = ed.show(PATH)
    assert next(s for s in after.track["sections"] if s["kind"] == "drop")["start_bar"] == 29
    assert any(i.start_bar == 29 and i.effect == "hit" for i in after.items)
    assert all(not scope_at(i, 25.1) for i in after.items if i.start_bar == 25 and i.effect == "hit")
    lasers = lambda show, layer: [i.start_bar for i in show.items if i.effect == "laser" and i.layer == layer]
    assert 25 in lasers(before, "auto") and 29 in lasers(after, "auto") and not any(24 <= bar < 29 for bar in lasers(after, "auto"))
    assert lasers(after, "reczne") == lasers(before, "reczne") == [26]                  # his own stay where he put them
    for bar in (20, 27.1, 32, 54.5, 90):
        assert frame(ed, before, bar) == frame(ed, after, bar)
    assert after.track["director_home_sections"] == before.track["sections"]
    saved = load_show(ed.live.shows_dir / f"{track_slug(PATH)}.json")
    assert saved.track["director_beat_sections"][0][0] == [[28.25, 31], [24, 27]]
    assert frame(ed, saved, 29.01) == frame(ed, after, 29.01)


def test_fully_pinned_range_refuses_local_change(ed):
    known_sections(ed)
    ed.director_pin(PATH, {"start": 10, "end": 20, "group": "scene"})
    with pytest.raises(ValueError, match="cały wybrany odcinek"):
        ed.director_variant(PATH, {"start": 12, "end": 16, "group": "heads", "style": "disco", "bar": 14})
