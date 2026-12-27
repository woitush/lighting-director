"""The owner's presets: made, named, changed, used; a finished show keeps the ones it was made with."""
import copy
import json

import pytest

from lightshow import fragments, mystyle, presets
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import EditorError
from lightshow.engine import render
from lightshow.generate import generate, styles
from lightshow.show import validate
from test_blocks import PATH, ed  # noqa: F401  (ed is a fixture)
from test_mystyle import GRID, MOVES, PARTS, SECTIONS, show_file

SPEC = presets.PLAIN


@pytest.fixture
def learned():
    show_file(fragments.FOLDER)
    show_file(fragments.FOLDER, "drugi", drop=2)
    return mystyle.save(mystyle.learn([("stary", PARTS, MOVES), ("drugi", PARTS, MOVES)]))


def make(rig, style):
    show = generate("H:/a.mp3", SECTIONS, GRID, rig, autoloop_bank(), style)
    assert validate(show, rig) == [] and show.track["style"] == style
    return show


def loops(show):
    return [i.params["loop"] for i in show.items if i.effect == "autoloop"]


def test_a_preset_is_saved_renamed_and_deleted():
    assert presets.save("  Deszcz   majowy ", SPEC | {"base": "disco", "level": 0.5}) == "Deszcz majowy"
    assert "Deszcz majowy" in styles() and presets.get("Deszcz majowy")["level"] == 0.5
    presets.save("Burza", SPEC | {"base": "techno"}, was="Deszcz majowy")
    assert "Deszcz majowy" not in styles() and presets.get("Burza")["base"] == "techno"
    presets.delete("Burza")
    assert "Burza" not in styles()
    with pytest.raises(ValueError, match="nie ma presetu"):
        presets.delete("Burza")


def test_a_built_in_preset_can_be_changed_and_brought_back(learned):
    presets.save("spokojny", SPEC | {"level": 0.4}, was="spokojny")
    assert presets.get("spokojny")["level"] == 0.4 and next(p for p in presets.listing()["presets"] if p["name"] == "spokojny")["changed"]
    presets.delete("spokojny")
    assert presets.get("spokojny") == presets.BUILT_IN["spokojny"]
    with pytest.raises(ValueError, match="gotowy"):
        presets.delete("spokojny")


@pytest.mark.parametrize("name, spec", [
    ("", {}), ("x" * 25, {}), ("mój", {}), ("BigRoom", {}), ("Spokojny", {}), ("a\x07", {}), ("a", {"base": "spokojny"}), ("a", {"level": 2}), ("a", {"level": True}),
    ("a", {"level": float("nan")}), ("a", {"blink": "zawsze"}), ("a", {"colors": ["red"]}), ("a", {"colors": ["#ffffff"] * 5}), ("a", {"motion": "x"}),
    ("a", {"cycle": 3}), ("a", {"position": "x"}), ("a", {"sources": "stary"}), ("a", {"strobe": 1}), ("a", [])])
def test_a_wrong_preset_is_refused_and_nothing_is_written(name, spec):
    with pytest.raises(ValueError):
        presets.save(name, SPEC | spec if isinstance(spec, dict) else spec)
    assert not presets._file().is_file()


def test_a_broken_file_is_never_written_over_and_a_broken_preset_spares_the_others():
    presets.save("dobry", SPEC | {"base": "disco"})
    data = json.loads(presets._file().read_text(encoding="utf-8")) | {"zły": {"base": "x"}}
    presets._file().write_text(json.dumps(data), encoding="utf-8")
    assert "dobry" in styles() and "zły" not in styles()
    presets.save("nowy", SPEC | {"base": "disco"})
    assert set(json.loads(presets._file().read_text(encoding="utf-8"))) == {"dobry", "zły", "nowy"}
    presets._file().write_text("{", encoding="utf-8")
    assert "dobry" not in styles()
    with pytest.raises(ValueError, match="przeczytać"):
        presets.save("nowy", SPEC)
    assert presets._file().read_text(encoding="utf-8") == "{"


@pytest.mark.parametrize("base", presets.BASES)
def test_what_a_preset_says_is_what_plays(learned, rig, base):
    presets.save("test", SPEC | {"base": base, "level": 0.5, "blink": "rare", "colors": ["#ff0000", "#0000ff"], "motion": "tilt", "cycle": 1,
                                 "position": "up", "strobe": False, "hit": False})
    show = make(rig, "test")
    assert {i.effect for i in show.items} == {"autoloop", "uv"}                  # calm: no lasers either
    assert all((l["heads"]["motion"], l["heads"]["cycle"], l["heads"]["position"]) == ("tilt", 1, "up") for l in loops(show))
    seen = set()
    for n in range(1, 280):
        for key, state in render(show, rig, GRID.seconds_at(1 + n / 4 + .02)).items():
            assert state.intensity <= 0.51
            if state.intensity > 0 and not key.startswith("cob"):
                seen.add(state.color)
    assert seen and seen <= {(1.0, 0.0, 0.0), (0.0, 0.0, 1.0)}


def test_strobe_can_be_turned_on_where_the_base_has_none(rig):
    presets.save("disco strobo", SPEC | {"base": "disco"})
    assert any(i.effect == "strobe" for i in make(rig, "disco strobo").items)


def test_mine_only_from_chosen_songs(learned, rig):
    source = {p["start"]: p["from"] for p in fragments.load(learned)["phrases"]}
    presets.save("jeden", SPEC | {"sources": ["drugi"]})
    presets.save("jeden ostry", SPEC | {"sources": ["drugi"], "blink": "often"})
    for name in ("jeden", "jeden ostry"):
        assert {source[l["phrase"]["start"]] for l in loops(make(rig, name))} == {"drugi"}
    presets.save("nikt", SPEC | {"sources": ["skasowany"]})
    with pytest.raises(ValueError, match="nikt"):
        make(rig, "nikt")


def test_changing_a_preset_changes_no_finished_show_until_it_is_asked_for(learned, ed):
    items = lambda: copy.deepcopy([(i.start_bar, i.end_bar, i.params) for i in ed.show(PATH).items])
    ed.put_style(PATH, "spokojny", 1, 33)
    ed.put_style(PATH, "ostry meksyk", 33, 49)
    before = items()
    assert ed.state(PATH)["presets_changed"] == []
    presets.save("spokojny", SPEC | {"level": 0.3, "blink": "rare"}, was="spokojny")
    assert items() == before and ed.state(PATH)["presets_changed"] == ["spokojny"]
    ed.put_style(PATH, "spokojny", 1, 17, was=1)                         # shortened: still the old one
    level = lambda: {i.params["loop"].get("level") for i in ed.show(PATH).items if i.start_bar < 17 and i.effect == "autoloop"}
    assert level() == {0.7}
    ed.use_preset(PATH, "spokojny")
    assert level() == {0.3} and ed.state(PATH)["presets_changed"] == []
    ed.undo(PATH)
    assert level() == {0.7}
    ed.put_style(PATH, "spokojny", 17, 25)                               # a new block: the preset as it is now
    assert level() == {0.3}


def test_a_show_plays_on_when_its_preset_was_deleted_or_renamed(learned, ed):
    presets.save("mgła", SPEC | {"level": 0.6})
    ed.put_style(PATH, "mgła", 1, 33)
    presets.delete("mgła")
    ed.put_style(PATH, "mgła", 1, 17, was=1)
    assert ed.state(PATH)["style_blocks"][0]["style"] == "mgła" and ed.state(PATH)["presets_changed"] == []
    with pytest.raises(EditorError):
        ed.set_style(PATH, "mgła")
    presets.save("dym", SPEC | {"level": 0.5})
    ed.use_preset(PATH, "dym", was="mgła")
    assert [b["style"] for b in ed.state(PATH)["style_blocks"]] == ["dym"] and list(ed.show(PATH).track["presets"]) == ["dym"]
