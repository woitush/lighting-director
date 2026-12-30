"""The "Jasność" block: brightness that goes evenly from its first to its last moment, over whatever plays."""
import json

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import ACTIONS, Editor, EditorError
from lightshow.effects import HEADS, PARS
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show, validate
from lightshow.vdj_db import Track

GRID = Grid(bpm=120.0, first_beat=0.0)
COB = ("cob_1", "cob_2")
PATH = r"H:\Pietro - NOKTURN (Extended).mp3"


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


def lights(start=1, end=33, level=0.8, layer="auto"):
    return Item(layer, "hit", start, end, {"fixtures": [*PARS, *HEADS, *COB], "level": level})


def fade(start, end, a, b, groups=("heads", "pars", "cob"), **more):
    return Item("reczne", "fade", start, end, {"from": a, "to": b, "groups": list(groups), "lane": "Jasność"} | more)


def at(rig, bar, *items, extra=(), mix=None, **track):
    return render(Show({"path": PATH} | track, GRID, list(items)), rig, GRID.seconds_at(bar), extra=extra, mix=mix)


def test_goes_evenly_from_the_first_to_the_last_moment_and_is_gone_after(rig):
    items = lights(), fade(9, 13, 1.0, 0.0)
    level = lambda bar: at(rig, bar, *items)["par_rgb_a"].intensity
    assert [level(b) for b in (8.99, 9, 10, 11, 12)] == pytest.approx([0.8, 0.8, 0.6, 0.4, 0.2])
    assert level(12.999) == pytest.approx(0.0, abs=0.001)
    assert level(13) == pytest.approx(0.8)                        # the drop is back at full


def test_brightens_too_and_only_the_chosen_lamps(rig):
    frame = at(rig, 11, lights(), fade(9, 13, 0.2, 1.0, groups=["heads"]))
    assert all(frame[k].intensity == pytest.approx(0.8 * 0.6) for k in HEADS)
    assert all(frame[k].intensity == pytest.approx(0.8) for k in (*PARS, *COB))


def test_colour_and_movement_go_on(rig):
    move = Item("auto", "move", 1, 33, ACTIONS["q"]["params"])
    plain, dim = at(rig, 11, move), at(rig, 11, move, fade(9, 13, 1.0, 0.0))
    assert all(dim[k].target == plain[k].target and dim[k].color == plain[k].color for k in HEADS)
    assert all(plain[k].intensity > 0 and dim[k].intensity == pytest.approx(plain[k].intensity / 2) for k in HEADS)


def test_your_accents_stay_at_full_but_the_automations_do_not(rig):
    dark = fade(9, 13, 0.0, 0.0)
    mine = Item("reczne", "hit", 10, 11, {"fixtures": list(COB), "level": 1.0, "lane": "Rec 3"})
    frame = at(rig, 10.5, lights(), dark, mine)
    assert all(frame[k].intensity == 1.0 for k in COB) and all(frame[k].intensity == 0 for k in PARS)
    assert at(rig, 10.5, lights(), mine, dark)["cob_1"].intensity == 1.0          # whichever was made first
    shown = Item("reczne", "hit", 10, 10_010, {"fixtures": list(COB), "level": 1.0})
    assert at(rig, 10.5, lights(), dark, extra=[shown])["cob_1"].intensity == 1.0       # a key tried in Edycja


def test_blackout_still_wins(rig):
    black = Item("reczne", "blackout", 10, 11, {"lane": "Rec 3"})
    assert all(s.intensity == 0 for s in at(rig, 10.5, lights(), fade(9, 13, 1.0, 1.0), black).values())


def test_works_on_a_solo_block_and_with_the_mixer(rig):
    solo = Item("reczne", "palette", 1, 33, ACTIONS["1"]["params"] | {"only": ["color"], "solo": True, "lane": "Rec 4"})
    full, half = at(rig, 11, solo), at(rig, 11, solo, fade(9, 13, 1.0, 0.0))
    assert all(full[k].intensity > 0 and half[k].intensity == pytest.approx(full[k].intensity / 2) for k in PARS)
    assert at(rig, 11, lights(), fade(9, 13, 1.0, 0.0), mix={"auto": 0.5})["cob_1"].intensity == pytest.approx(0.2)


def test_of_two_on_the_same_lamps_the_later_start_wins(rig):
    frame = at(rig, 11, lights(level=1.0), fade(9, 13, 0.5, 0.5), fade(10, 12, 0.9, 0.9, groups=["pars"]))
    assert frame["par_rgb_a"].intensity == pytest.approx(0.9) and frame["head_1"].intensity == pytest.approx(0.5)


def test_a_muted_lane_does_nothing(rig):
    frame = at(rig, 11, lights(), fade(9, 13, 0.0, 0.0), lanes=[{"name": "Jasność", "group": "fade", "mute": True}])
    assert frame["cob_1"].intensity == pytest.approx(0.8)


@pytest.mark.parametrize("bad", [{"from": 1.2}, {"to": -0.1}, {"from": "x"}, {"to": True}, {"to": float("nan")},
                                 {"groups": []}, {"groups": ["lasers"]}, {"groups": "pars"}])
def test_odd_values_are_refused(rig, bad):
    assert validate(Show({}, GRID, [fade(9, 13, 1.0, 0.0)]), rig) == []
    assert validate(Show({}, GRID, [fade(9, 13, 1.0, 0.0, **bad)]), rig)


# ---- the editor
@pytest.fixture
def ed(tmp_path, rig):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    grid = Grid(bpm=128.0, first_beat=0.0)
    live.tracks = {PATH.lower(): Track(grid, grid.seconds_at(107), [(grid.seconds_at(49), grid.seconds_at(65))])}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    return Editor(live)


def item(ed, n):
    return ed.state(PATH)["items"][n]


def test_add_change_move_and_undo(ed, tmp_path):
    n = ed.add_fade(PATH, 33, 49)
    new = item(ed, n)
    assert (new["effect"], new["lane"], new["start"], new["end"]) == ("fade", "Jasność", 33, 49)
    assert (new["from"], new["to"], new["groups"]) == (1.0, 0.0, ["heads", "pars", "cob", "home"])
    assert set(new["lamps"]) == {*HEADS, *PARS, *COB, "dom"} and new["label"] == "Ściemnianie 100–0%"
    ed.set_fade(PATH, n, level_to=0.3)
    ed.set_fade(PATH, n, groups=["cob", "heads"])
    assert (item(ed, n)["from"], item(ed, n)["to"], item(ed, n)["groups"]) == (1.0, 0.3, ["heads", "cob"])
    ed.move_item(PATH, n, 35, 40)
    saved = json.loads(next((tmp_path / "shows").glob("*.json")).read_text(encoding="utf-8"))
    assert saved["items"][n]["params"] == {"from": 1.0, "to": 0.3, "groups": ["heads", "cob"], "home": False, "lane": "Jasność"}
    ed.undo(PATH); ed.undo(PATH); ed.undo(PATH)
    assert (item(ed, n)["to"], item(ed, n)["end"], len(item(ed, n)["groups"])) == (0.0, 49, 4)
    ed.undo(PATH)
    assert not [i for i in ed.state(PATH)["items"] if i["effect"] == "fade"]


@pytest.mark.parametrize("levels,label", [((0, 1), "Rozjaśnianie 0–100%"), ((1, 0.3), "Ściemnianie 100–30%"), ((0.4, 0.4), "Jasność 40%")])
def test_the_label_says_what_it_does(ed, levels, label):
    assert item(ed, ed.add_fade(PATH, 33, 49, *levels))["label"] == label


def test_refusals_change_nothing(ed):
    n = ed.add_fade(PATH, 33, 49)
    other = next(i for i, x in enumerate(ed.show(PATH).items) if x.effect != "fade")
    before, depth = ed.state(PATH)["items"], len(ed.history[PATH])
    for call in (lambda: ed.add_fade(PATH, 49, 33), lambda: ed.add_fade(PATH, 0, 8), lambda: ed.add_fade(PATH, 40, 9999),
                 lambda: ed.add_fade(PATH, 40, 40.01), lambda: ed.add_fade(PATH, 33, 49, 2.0, 0.0), lambda: ed.add_fade(PATH, 33, float("nan")),
                 lambda: ed.set_fade(PATH, n), lambda: ed.set_fade(PATH, n, level_to=1.5), lambda: ed.set_fade(PATH, n, level_from=True),
                 lambda: ed.set_fade(PATH, n, groups=[]), lambda: ed.set_fade(PATH, n, groups=["x"]), lambda: ed.set_fade(PATH, n, groups=[["heads"]]),
                 lambda: ed.set_fade(PATH, other, level_to=0.5)):
        with pytest.raises(EditorError):
            call()
    assert ed.state(PATH)["items"] == before and len(ed.history[PATH]) == depth


def test_stays_when_the_automation_is_worked_out_again(ed):
    ed.add_fade(PATH, 33, 49)
    ed.set_style(PATH, next(s for s in ed.state(PATH)["styles"] if s != ed.state(PATH)["style"]))
    assert [(i["start"], i["end"]) for i in ed.state(PATH)["items"] if i["effect"] == "fade"] == [(33, 49)]


def test_an_older_show_gets_the_lane_muted_only_when_all_its_lanes_are(ed):
    lanes = ed.show(PATH).track["lanes"]
    for muted in (False, True):
        lanes[:] = [l | {"mute": muted} for l in lanes if l["group"] != "fade"]
        (lane,) = [l for l in ed.show(PATH).track["lanes"] if l["group"] == "fade"]
        assert bool(lane.get("mute")) is muted


def test_over_http(ed):
    import threading, urllib.error, urllib.request
    from lightshow.live import make_live_server
    server = make_live_server(ed.live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(url, **body):
        request = urllib.request.Request(base + url, json.dumps({"path": PATH} | body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
    try:
        code, made = post("/editor/fade/add", start=33, end=49, **{"from": 0, "to": 1})
        assert code == 200
        assert post("/editor/fade/set", id=made["id"], to=0.5, groups=["pars"])[0] == 200
        (new,) = [i for i in ed.live.editor().state(PATH)["items"] if i["effect"] == "fade"]
        assert (new["id"], new["from"], new["to"], new["groups"]) == (made["id"], 0.0, 0.5, ["pars"])
        assert post("/editor/fade/set", id=made["id"], to="dużo")[0] == 400
        assert post("/editor/fade/add", start=33)[0] == 400
    finally:
        server.shutdown(); ed.live.stop(); server.server_close()
