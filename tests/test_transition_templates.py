import copy
import json

import pytest

from lightshow import fragments
from lightshow.editor import ACTIONS, DEFAULT_LANES, Editor, EditorError
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.show import Item, Show, validate


SOURCE = "source-demo.wav"
TARGET = "target-demo.wav"
GRID = Grid(120, 0)


@pytest.fixture
def templates_editor(rig, tmp_path):
    def show(path):
        sections = [{"kind": "build", "start_bar": 1, "end_bar": 9},
                    {"kind": "drop", "start_bar": 9, "end_bar": 17},
                    {"kind": "groove", "start_bar": 17, "end_bar": 33}]
        return Show({"path": path, "sections": sections, "lanes": copy.deepcopy(DEFAULT_LANES)}, GRID, [])

    source, target = show(SOURCE), show(TARGET)
    live = Live(source, rig, rig.cal)
    live.track_shows = {SOURCE: source, TARGET: target}
    live.shows_dir, live.analysis_dir = tmp_path / "shows" / "tracks", tmp_path / "analysis"
    return Editor(live), source, target


def saved(editor):
    reply = editor.save_transition_template(SOURCE, {"name": "Próba", "start": 5, "drop": 9, "end": 11})
    return reply["template"]["id"], reply["skipped"]


def request(template, **fields):
    return {"template": template, "start": 12, "drop": 20, "end": 21, "bar": 20.05} | fields


def fitted(show):
    return [i for i in show.items if i.params.get("transition_template")]


def test_fit_protects_manual_cues_and_pins_and_preserves_exact_drop(templates_editor):
    editor, source, target = templates_editor
    source.items[:] = [
        Item("reczne", "move", 6, 8, ACTIONS["q"]["params"] | {"only": ["target"], "lane": "Rec 1"}),
        Item("reczne", "blackout", 8, 9, {"lane": "Rec 3"}),
        Item("reczne", "hit", 9, 9.5, {"fixtures": ["par_rgb_a"], "level": .8, "lane": "Rec 3"}),
        Item("reczne", "laser", 9.5, 10, {"laser": "laser_green", "lane": "Laser"}),
    ]
    before_source = copy.deepcopy(source)
    existing = Item("reczne", "move", 15, 15.5, ACTIONS["r"]["params"] | {"only": ["target"], "lane": "Rec 1"})
    target.items.append(existing)
    target.track["director_pins"] = [{"start": 18.5, "end": 19, "group": "pars"}]
    original = copy.deepcopy(target)
    template, skipped = saved(editor)
    assert skipped == 1
    assert source == before_source
    assert not editor.live.shows_dir.exists()
    assert editor.transition_templates()["templates"] == [{"id": template, "name": "Próba", "before": 4, "after": 2, "blocks": 3}]
    with pytest.raises(EditorError, match="już istnieje"):
        saved(editor)
    preview = editor.apply_transition_template(TARGET, request(template))
    assert preview["inserted"] == 5
    assert preview["skipped"] == 2
    assert preview["before"]["dmx"] != preview["after"]["dmx"]
    assert target == original
    assert not editor.live.shows_dir.exists()

    editor.apply_transition_template(TARGET, request(template, action="apply", token=preview["token"]))
    assert target.items[0] == existing
    assert [(i.effect, i.start_bar, i.end_bar) for i in fitted(target)] == [
        ("move", 14, 15), ("move", 15.5, 18), ("fade", 18, 18.5), ("fade", 19, 20), ("hit", 20, 20.25),
    ]
    assert all(i.params.get("home") is False for i in fitted(target) if i.effect == "fade")
    with pytest.raises(EditorError, match="brak miejsca"):
        editor.apply_transition_template(TARGET, request(template))
    editor.move_item(TARGET, target.items.index(fitted(target)[-1]), 20.125, 20.375)
    assert fitted(target)[-1].start_bar == pytest.approx(20.125)
    editor.undo(TARGET)
    editor.undo(TARGET)
    assert editor.show(TARGET).items == original.items


def set_fragment(name, lamps):
    file = fragments.FOLDER / f"{name}.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps({"name": name, "bars": 11, "bpm": 120, "lamps": lamps}), encoding="utf-8")


def test_imported_curve_retimes_on_both_sides_and_keeps_source_phase_when_trimmed(templates_editor):
    editor, source, target = templates_editor
    lamp = {"level": [[1, 0], [9, .8], [11, .8]], "color": [[1, 11, "#ff0000", "#00ff00"]]}
    set_fragment("demo", {"par_rgb_a": lamp})
    original = Item("reczne", "fragment", 1, 17, {"fragment": "demo", "from_bar": 1})
    source.items.append(original)
    at = 8.25
    ordinary = render(source, editor.live.rig, GRID.seconds_at(at))["par_rgb_a"]
    unity = render(Show(source.track, GRID, [Item("reczne", "fragment", 1, 17, original.params | {"time_scale": 1})]),
                   editor.live.rig, GRID.seconds_at(at))["par_rgb_a"]
    assert ordinary == unity
    assert ordinary.intensity == pytest.approx(.725)

    template, _ = saved(editor)
    proposed = editor.apply_transition_template(TARGET, request(template))
    editor.apply_transition_template(TARGET, request(template, action="apply", token=proposed["token"]))
    first, second = fitted(target)
    assert (first.start_bar, first.end_bar, first.params["from_bar"], first.params["time_scale"]) == (12, 20, 5, 2)
    assert (second.start_bar, second.end_bar, second.params["from_bar"], second.params["time_scale"]) == (20, 21, 9, .5)
    expected = render(source, editor.live.rig, GRID.seconds_at(at))["par_rgb_a"]
    mapped = 20 + (at - 9) * 2
    assert render(target, editor.live.rig, GRID.seconds_at(mapped))["par_rgb_a"] == expected
    editor.trim_items(TARGET, [target.items.index(first)], 16, "start")
    assert fitted(target)[0].params["from_bar"] == 7
    assert render(target, editor.live.rig, GRID.seconds_at(mapped))["par_rgb_a"] == expected


def test_retiming_reuses_flicker_filter_and_never_uses_special_fixture_fragments(templates_editor, monkeypatch):
    from lightshow import flicker

    editor, source, target = templates_editor
    lamp = {"level": [[1, 0], [9, 1], [11, 0]], "color": []}
    set_fragment("normal", {"par_rgb_a": lamp})
    set_fragment("special", {"laser_green": lamp})
    source.items.extend(Item("reczne", "fragment", 1, 17, {"fragment": name, "from_bar": 1})
                        for name in ("normal", "special"))
    template, skipped = saved(editor)
    assert skipped == 2
    calls = []
    monkeypatch.setattr(flicker, "calm", lambda lamps, seconds_per_bar: calls.append(seconds_per_bar) or lamps)
    proposed = editor.apply_transition_template(TARGET, request(template))
    assert calls == [1.0]  # 2 s per destination bar, playback at half the original bar length
    set_fragment("normal", {"par_rgb_a": lamp | {"level": [[1, .2], [11, .3]]}})
    with pytest.raises(EditorError, match="świeży podgląd"):
        editor.apply_transition_template(TARGET, request(template, action="apply", token=proposed["token"]))
    assert not target.items
    invalid = Item("reczne", "fragment", 1, 4, {"fragment": "normal", "time_scale": 0})
    assert any("złe tempo" in error for error in validate(Show(target.track, GRID, [invalid]), editor.live.rig))


def test_unclaimed_automatic_entrance_accent_and_active_destination_lane(templates_editor):
    editor, source, target = templates_editor
    source.items.extend([
        Item("reczne", "move", 5, 9, ACTIONS["q"]["params"] | {"only": ["target"], "lane": "Rec 1"}),
        Item("auto", "hit", 9, 9.5, {"fixtures": ["cob_1"], "level": .8}),
        Item("auto", "strobe", 9, 9.5, {"fixtures": ["cob_2"], "hz": 10}),
    ])
    template, _ = saved(editor)
    next(l for l in target.track["lanes"] if l["name"] == "Rec 1")["mute"] = True
    proposed = editor.apply_transition_template(TARGET, request(template))
    editor.apply_transition_template(TARGET, request(template, action="apply", token=proposed["token"]))
    move, accent = fitted(target)
    assert move.params["lane"] != "Rec 1"
    assert not next(l for l in target.track["lanes"] if l["name"] == move.params["lane"]).get("mute")
    assert accent.effect == "hit" and accent.start_bar == 20 and accent.params["fixtures"] == ["cob_1"]
