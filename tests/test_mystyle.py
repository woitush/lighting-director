"""The style "mój": patterns learned from the owner's shows, played as ordinary automatic blocks."""
import json

import pytest

from lightshow import fragments, mystyle
from lightshow.analysis import Section
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import EditorError
from lightshow.engine import render
from lightshow.generate import generate, styles
from lightshow.grid import Grid
from lightshow.show import Item, validate
from test_blocks import PATH, ed  # noqa: F401  (ed is a fixture)

GRID = Grid(bpm=120.0, first_beat=0.0)                                   # a bar is 2 s
SECTIONS = [Section("intro", 1, 17), Section("build", 17, 25), Section("drop", 25, 41), Section("break", 41, 49),
            Section("drop", 49, 65), Section("outro", 65, 73)]
PARTS = [{"kind": s.kind, "start_bar": s.start_bar, "end_bar": s.end_bar} for s in SECTIONS]
LAMPS = ("par_rgb_a", "par_rgb_b", "head_1", "cob_1")


def beat(a, b, per_bar, low=0.0):
    """On for half of every step, `per_bar` steps a bar."""
    out = []
    for n in range(int((b - a) * per_bar)):
        t = a + n / per_bar
        out += [[t, low], [t, 1.0], [t + .5 / per_bar, 1.0], [t + .5 / per_bar, low]]
    return out


def show_file(folder, name="stary", drop=4, bpm=120.0):
    level = [[1, 0.4], [25, 0.4], *beat(25, 41, drop), [41, 0.0], [41, 0.3], [49, 0.3], *beat(49, 65, 2), [65, 0.0], [65, 0.5], [73, 0.2]]
    color = [[1, 25, "#0000ff", "#0000ff"], [25, 65, "#00ff00", "#00ff00"], [65, 73, "#ff0000", "#ff0000"]]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.json").write_text(json.dumps({"name": "Ktoś - Stary Numer (Mix)", "bars": 73, "bpm": bpm,
                                                     "lamps": {k: {"level": level, "color": color} for k in LAMPS}}), encoding="utf-8")


MOVES = [Item("reczne", "move", 1, 25, {"position": "up", "motion": "stop"}), Item("reczne", "move", 25, 73, {"position": "dj", "motion": "circle"})]


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(fragments, "FOLDER", tmp_path / "fragmenty")
    return tmp_path / "fragmenty"


@pytest.fixture
def learned(folder):
    show_file(folder)
    return mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))


def loops(show):
    return [i for i in show.items if i.effect == "autoloop"]


def test_the_short_repeating_patterns_are_found_in_their_sections(folder):
    show_file(folder)
    found = mystyle.patterns(fragments.load("stary"), PARTS)
    drops = [p for p in found if p["kind"] == "drop"]
    assert [(p["start"], p["bars"], p["weight"], p["moving"]) for p in drops] == [(25, 1, 16, True), (49, 1, 16, True)]
    assert drops[0]["busy"] > drops[1]["busy"] > 1
    assert next(p for p in found if p["kind"] == "intro")["moving"] is False


def test_a_part_where_nothing_repeats_gives_its_beginning(folder):
    show_file(folder)
    found = mystyle.patterns(fragments.load("stary"), [{"kind": "outro", "start_bar": 65, "end_bar": 73}])
    assert {p["kind"] for p in found} == {"outro"} and found[-1]["bars"] == 4 and found[-1]["start"] == 65


def test_a_learned_pattern_shows_the_same_light_as_the_show_it_comes_from(learned):
    style, source = fragments.load(learned), fragments.load("stary")
    assert style["phrases"]
    for p in style["phrases"]:
        for k in range(int(p["bars"] * 40)):
            a, b = p["start"] + (k + .5) / 40, p["source_bar"] + (k + .5) / 40
            for lamp in LAMPS:
                x, y = style["lamps"][lamp], source["lamps"][lamp]
                assert fragments.level_at(x, a) == pytest.approx(fragments.level_at(y, b), abs=.002)
                assert fragments.color_at(x, a) == fragments.color_at(y, b)


def test_mine_is_a_whole_show_of_ordinary_automatic_blocks(learned, rig):
    show = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    assert validate(show, rig) == [] and show.track["style"] == "mój" and all(i.layer == "auto" for i in show.items)
    for bar in range(1, 73):
        assert sum(i.start_bar <= bar + .5 < i.end_bar for i in loops(show)) == 1, bar
    assert all(i.params["loop"]["name"] == "Twój: Stary Numer" for i in loops(show))
    frame = render(show, rig, GRID.seconds_at(26.05))
    assert frame["par_rgb_a"].color == (0.0, 1.0, 0.0) and frame["head_1"].target is not None and frame["head_1"].intensity > .9
    show.track["contrast"] = 0                                                                # as the pattern was made
    assert render(show, rig, GRID.seconds_at(3))["par_rgb_a"].intensity == pytest.approx(.4, abs=.01)
    show.track.pop("contrast")
    assert render(show, rig, GRID.seconds_at(3))["par_rgb_a"].intensity < .25                     # usually a quiet part is darker
    assert render(show, rig, GRID.seconds_at(72.9))["par_rgb_a"].intensity < .2                    # the outro fades
    again = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    assert [i.params for i in again.items] == [i.params for i in show.items]


def test_heads_point_where_the_owner_points_them(learned, rig):
    show = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    spot = {i.start_bar: (i.params["loop"]["heads"]["position"], i.params["loop"]["heads"]["motion"]) for i in loops(show)}
    assert spot[1] == ("up", "stop") and spot[25] == spot[49] == ("dj", "circle")


def test_the_strobe_before_a_drop_keeps_the_rules_and_the_owners_strobes(learned, rig):
    show = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    strobes = [(i.start_bar, i.end_bar) for i in show.items if i.effect == "strobe"]
    assert [b for _, b in strobes] == [25, 49] and all(.9 < b - a <= 1 for a, b in strobes)
    clear = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój", keep_clear=[(20, 21)])
    assert [i.end_bar for i in clear.items if i.effect == "strobe"] == [49]


def test_a_pattern_that_would_become_an_endless_strobe_is_never_played(folder, rig):
    show_file(folder, drop=8)                                            # 4 flashes a second here, 6 at 180 BPM
    name = mystyle.save(mystyle.learn([("stary", PARTS, [])]))
    fast = next(p for p in fragments.load(name)["phrases"] if p["source_bar"] == 25)
    phrase = {"fragment": name, "start": fast["start"], "bars": fast["bars"]}
    assert mystyle.problem(phrase, 2.0) is None and "miga" in mystyle.problem(phrase, 240 / 180)
    assert 120 <= fast["max_bpm"] < 180 and mystyle.problem(phrase, 240 / fast["max_bpm"]) is None
    show = generate(PATH, SECTIONS, Grid(180.0, 0.0), rig, autoloop_bank(), "mój")
    assert validate(show, rig) == [] and all(i.params["loop"]["phrase"]["start"] != fast["start"] for i in loops(show))
    loops(show)[0].params["loop"]["phrase"] = phrase                     # put there by hand it is refused
    assert any("miga" in e for e in validate(show, rig))


def test_a_short_fast_burst_may_not_come_back_with_every_turn_of_the_loop(folder):
    burst = [[1, 1.0], *beat(1, 1.75, 16), [1.75, 1.0], [5, 1.0]]            # 8 flashes a second for 1.5 s, every 4 bars
    folder.mkdir(parents=True)
    (folder / "moj-styl-1.json").write_text(json.dumps({"name": "x", "bars": 5, "lamps": {k: {"level": burst, "color": []} for k in LAMPS}}), encoding="utf-8")
    assert "miga" in mystyle.problem({"fragment": "moj-styl-1", "start": 1, "bars": 4}, 2.0)


def test_without_its_file_a_block_is_refused_but_the_room_is_not_dark(learned, rig, folder):
    show = generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    (folder / f"{learned}.json").unlink()
    assert any("nie ma pliku" in e for e in validate(show, rig))
    assert render(show, rig, GRID.seconds_at(3))["par_rgb_a"].intensity > .1
    for wrong in ({}, {"fragment": learned, "start": "x", "bars": 1}, {"fragment": learned, "start": 1, "bars": 0}, {"fragment": learned, "start": 1, "bars": float("nan")}):
        assert mystyle.problem(wrong, 2.0)


def test_learning_again_leaves_the_older_file_alone(learned, folder):
    before = (folder / f"{learned}.json").read_bytes()
    second = mystyle.save(mystyle.learn([("stary", PARTS[:3], MOVES)]))
    assert (learned, second, mystyle.newest()) == ("moj-styl-1", "moj-styl-2", "moj-styl-2")
    assert (folder / "moj-styl-1.json").read_bytes() == before


def test_the_style_is_offered_only_once_learned(folder, rig, ed):
    assert "mój" not in styles() and "mój" not in ed.state(PATH)["styles"]
    with pytest.raises(EditorError):
        ed.set_style(PATH, "mój")
    with pytest.raises(ValueError, match="nie jest jeszcze"):
        generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "mój")
    show_file(folder)
    mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))
    assert "mój" in ed.state(PATH)["styles"]
    ed.set_style(PATH, "mój")
    state = ed.state(PATH)
    assert state["style"] == "mój" and any(i["label"].startswith("Twój: ") for i in state["items"])
    ed.undo(PATH)
    assert ed.state(PATH)["style"] != "mój"


def test_a_wrong_tempo_estimate_does_not_let_a_flashing_pattern_in(folder, rig):
    show_file(folder, drop=8)
    mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))
    for p in fragments.load("moj-styl-1")["phrases"]:
        p["max_bpm"] = 300
    assert validate(generate(PATH, SECTIONS, Grid(180.0, 0.0), rig, autoloop_bank(), "mój"), rig) == []


def test_a_track_without_a_style_gets_mine_once_it_is_learned(folder, rig, ed):
    make = lambda: generate(PATH, SECTIONS, GRID, rig, autoloop_bank())
    assert make().track["style"] == "bigroom"
    show_file(folder)
    name = mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))
    assert make().track["style"] == "mój" and validate(make(), rig) == []
    ed.live.track_shows.clear()
    assert ed.live._track_show(PATH).track["style"] == "mój"
    assert generate(PATH, SECTIONS, GRID, rig, autoloop_bank(), "disco").track["style"] == "disco"      # a chosen one stays
    for p in fragments.load(name)["phrases"]:
        p["max_bpm"] = 0
    assert make().track["style"] == "bigroom"                                                          # nothing for this tempo
    (folder / f"{name}.json").write_text('{"lamps": {}, "phrases": [{}]}', encoding="utf-8")
    assert make().track["style"] == "bigroom"                                                          # a broken file never leaves it dark


def test_a_tempo_without_any_pattern_is_refused_and_nothing_changes(folder, ed):
    show_file(folder)
    mystyle.save(mystyle.learn([("stary", PARTS, MOVES)]))
    before = ed.state(PATH)
    for p in fragments.load("moj-styl-1")["phrases"]:
        p["max_bpm"] = 0
    with pytest.raises(EditorError, match="tempo"):
        ed.set_style(PATH, "mój")
    after = ed.state(PATH)
    assert (after["style"], after["can_undo"], len(after["items"])) == (before["style"], before["can_undo"], len(before["items"]))


def test_heard_hits_stay_out_of_a_patterns_own_fast_flashes(folder):
    from lightshow.beats import Beats
    from lightshow.rig import Rig
    from lightshow.show import Show
    # Two bars of 2 s: dark but for three quick flashes at the start of the second one.
    burst = [[1, 0.0], *[p for n in range(3) for p in ([2 + n / 10, 0.0], [2 + n / 10, 1.0], [2.05 + n / 10, 1.0], [2.05 + n / 10, 0.0])], [3, 0.0]]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "wzor.json").write_text(json.dumps({"name": "x", "bars": 3, "bpm": 120, "lamps": {k: {"level": burst, "color": []} for k in LAMPS}}), encoding="utf-8")
    phrase = {"fragment": "wzor", "start": 1, "bars": 2}
    seen = [mystyle.in_burst(phrase, n / 100, 2.0) for n in range(200)]
    assert not any(seen[:69]) and all(seen[72:140]) and not any(seen[155:])           # 0.6 s (0.3 bar) around bars 1.0-1.2
    assert mystyle.in_burst(phrase | {"skip": 1}, 0.1, 2.0) and not mystyle.in_burst(phrase, 0.1, 2.0)
    assert not mystyle.in_burst(phrase | {"fragment": "nie-ma"}, 1.1, 2.0)
    loop = autoloop_bank()[next(iter(autoloop_bank()))][0] | {"phrase": phrase}
    beats = Beats({"kick": [[1 + n / 4, 1.0] for n in range(32)], "clap": [], "hat": [], "stop": []})
    rig = Rig.load()
    show = lambda sense: Show({"path": "x", "sections": [{"kind": "drop", "start_bar": 1, "end_bar": 9}], "sense": sense, "beats": beats}, GRID,
                              [Item("auto", "autoloop", 1, 9, {"loop": loop})])
    level = lambda bar, sense: render(show(sense), rig, GRID.seconds_at(bar))["par_rgb_a"].intensity
    assert level(1.27, 1.0) > 0.5 > level(1.27, 0)                                     # a kick far from the burst shows
    assert level(2.27, 1.0) == level(2.27, 0)                                          # beside it, it does not
