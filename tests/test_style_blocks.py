"""Different styles in one track: blocks of a style on the timeline, and the presets made of the owner's patterns."""
import pytest

from lightshow import fragments, mystyle, presets
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import EditorError
from lightshow.engine import render
from lightshow.generate import generate, put_block, remake, styles
from lightshow.show import STROBE_MIN_GAP_BARS, Item, validate
from test_blocks import PATH, ed  # noqa: F401  (ed is a fixture)
from test_mystyle import GRID, MOVES, PARTS, SECTIONS, show_file

SONG = "H:/a.mp3"


@pytest.fixture
def learned():
    show_file(fragments.FOLDER)
    show_file(fragments.FOLDER, "drugi", drop=2)
    return mystyle.save(mystyle.learn([("stary", PARTS, MOVES), ("drugi", PARTS, MOVES)]))


def make(rig, style=None, blocks=None, **more):
    return generate(SONG, SECTIONS, GRID, rig, autoloop_bank(), style, blocks=blocks, **more)


def block(style, a, b):
    return {"style": style, "start_bar": a, "end_bar": b}


def look(show, rig, bar):
    return {k: (round(s.intensity, 4), s.color, s.target) for k, s in render(show, rig, GRID.seconds_at(bar)).items()}


def test_presets_are_there_once_the_patterns_are_learned():
    assert "spokojny" not in styles() and presets.names() == []
    show_file(fragments.FOLDER)
    mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))
    assert styles()[-3:] == ["mój", "spokojny", "ostry meksyk"] and list(presets.BUILT_IN) == presets.names()


def test_the_calm_preset_is_calm_even_in_a_drop_and_the_wild_one_is_wild_even_in_the_intro(learned, rig):
    calm, wild = make(rig, "spokojny"), make(rig, "ostry meksyk")
    phrases = {p["start"]: p for p in fragments.load(learned)["phrases"]}
    used = lambda show: [phrases[i.params["loop"]["phrase"]["start"]] for i in show.items if i.effect == "autoloop"]
    assert validate(calm, rig) == validate(wild, rig) == [] and (calm.track["style"], wild.track["style"]) == ("spokojny", "ostry meksyk")
    assert max(p["busy"] for p in used(calm)) <= 0.9 < 2 <= min(p["busy"] for p in used(wild))
    assert {i.effect for i in calm.items} <= {"autoloop", "uv"} and {"hit", "strobe"} <= {i.effect for i in wild.items}
    assert all(i.params["loop"]["heads"]["cycle"] == 4 for i in calm.items if i.effect == "autoloop")
    assert max(v for bar in range(1, 65) for v, _, _ in look(calm, rig, bar + .3).values()) <= 0.71


@pytest.mark.parametrize("base", ["bigroom", "mój"])
def test_a_block_plays_its_style_and_the_rest_stays_exactly_as_it_was(learned, rig, base):
    whole, calm = make(rig, base), make(rig, "spokojny")
    mixed = make(rig, base, [block("spokojny", 5, 30)])
    assert validate(mixed, rig) == [] and mixed.track["style"] == base
    for n in range(1, 72 * 8):
        bar = 1 + n / 8 + .03
        assert look(mixed, rig, bar) == look(calm if 5 <= bar < 30 else whole, rig, bar), bar


def test_stretching_a_block_shows_more_of_the_same_show(learned, rig):
    short, long = make(rig, "bigroom", [block("mój", 11, 20)]), make(rig, "bigroom", [block("mój", 6, 60)])
    for n in range(9 * 8):
        assert look(short, rig, 11 + n / 8 + .03) == look(long, rig, 11 + n / 8 + .03)


def test_strobes_of_two_styles_keep_their_distance(learned, rig):
    from lightshow.analysis import Section
    parts = [Section("groove", 1, 17), Section("drop", 17, 23), Section("drop", 23, 40)]
    show = generate(SONG, parts, GRID, rig, autoloop_bank(), "bigroom", blocks=[block("ostry meksyk", 20, 40)])
    strobes = sorted((i.start_bar, i.end_bar) for i in show.items if i.effect == "strobe")
    assert strobes and all(b[0] - a[1] >= STROBE_MIN_GAP_BARS for a, b in zip(strobes, strobes[1:])) and validate(show, rig) == []


def test_a_new_block_cuts_away_what_it_covers():
    old = [block("a", 1, 10), block("b", 10, 30)]
    assert put_block(old, block("c", 5, 12)) == [block("a", 1, 5), block("c", 5, 12), block("b", 12, 30)]
    assert put_block(old, block("c", 15, 20)) == [block("a", 1, 10), block("b", 10, 15), block("c", 15, 20), block("b", 20, 30)]
    assert put_block(old, block("c", 1, 40)) == [block("c", 1, 40)]


def test_the_editor_puts_moves_stretches_and_deletes_style_blocks(learned, ed):
    blocks = lambda: [(b["style"], b["start_bar"], b["end_bar"]) for b in ed.state(PATH)["style_blocks"]]
    end = ed.state(PATH)["sections"][-1]["end_bar"]
    ed.put_style(PATH, "spokojny", 1, 17)
    ed.put_style(PATH, "ostry meksyk", 17, 1e6)
    assert blocks() == [("spokojny", 1, 17), ("ostry meksyk", 17, end)]
    ed.put_style(PATH, "spokojny", 1, 25.2, was=1)                       # stretched over its neighbour
    assert blocks() == [("spokojny", 1, 25), ("ostry meksyk", 25, end)]
    ed.put_style(PATH, "disco", 25, end, was=25)                         # another style in the same place
    assert blocks()[1] == ("disco", 25, end)
    ed.delete_style(PATH, 1)
    assert blocks() == [("disco", 25, end)]
    ed.undo(PATH); ed.undo(PATH)
    assert blocks() == [("spokojny", 1, 25), ("ostry meksyk", 25, end)]
    ed.set_style(PATH, "techno")                                         # the whole track's style: the blocks stay
    assert ed.state(PATH)["style"] == "techno" and len(blocks()) == 2
    for wrong in (("nic", 1, 5, None), ("disco", 5, 5, None), ("disco", None, 5, None), ("disco", float("nan"), 5, None), ("disco", 1, 5, 99)):
        with pytest.raises(EditorError):
            ed.put_style(PATH, *wrong)
    with pytest.raises(EditorError):
        ed.delete_style(PATH, 2)
    assert len(blocks()) == 2


def test_the_owners_blocks_and_the_style_blocks_survive_new_sections(learned, ed, rig):
    show = ed.show(PATH)
    show.items.append(Item("reczne", "palette", 3, 5, {"palette": "Ice Blue", "lane": "Rec 2"}))
    ed.put_style(PATH, "spokojny", 1, 33)
    end = ed.state(PATH)["sections"][-1]["end_bar"]
    from lightshow.analysis import Section
    ed.set_sections(PATH, [Section("intro", 1, 9), Section("drop", 9, end - 4)])
    assert ed.state(PATH)["style_blocks"] == [block("spokojny", 1, 33)] and sum(i.layer == "reczne" for i in ed.show(PATH).items) == 1
    small = remake(ed.show(PATH), [Section("intro", 1, 9), Section("drop", 9, 21)], rig, autoloop_bank())
    assert small.track["style_blocks"] == [block("spokojny", 1, 21)]
