"""Several blocks at once: copy, paste, move and delete them as one step of Cofnij."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import Editor, EditorError
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import Item, load_show
from lightshow.vdj_db import Track

PATH, OTHER = r"H:\Pietro - NOKTURN (Extended).mp3", r"H:\Merkury - Other.mp3"


@pytest.fixture
def ed(tmp_path):
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    grid = Grid(bpm=128.0, first_beat=0.0)
    live.tracks = {p.lower(): Track(grid, grid.seconds_at(107), [(grid.seconds_at(49), grid.seconds_at(65))]) for p in (PATH, OTHER)}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    return Editor(live)


def record(ed, key, start, end, lane, path=PATH):
    """One block from start to end; returns its number."""
    ed.press(path, key, start, True, lane)
    ed.stop(path, end)
    return len(ed.show(path).items) - 1


def mine(ed, path=PATH):
    return [(i["label"], i["lane"], i["start"], i["end"]) for i in ed.state(path)["items"] if i["layer"] == "reczne"]


def pasted(ed, at=None):
    ids = ed.paste_items(PATH, at)["ids"]
    return [ed.state(PATH)["items"][n]["start"] for n in ids]


def chorus(ed):
    return [record(ed, "a", 33, 37, "Rec 2"), record(ed, "q", 34, 36.5, "Rec 1"), record(ed, "z", 35.25, 35.5, "Rec 3")]


def test_a_copied_chorus_lands_in_another_place_in_one_step(ed):
    ids = chorus(ed)
    before = mine(ed)
    assert ed.copy_items(PATH, ids) == 3 and ed.state(PATH)["clipboard"] == 3
    done = ed.paste_items(PATH, 81)
    shifted = [(l, lane, a + 48, b + 48) for l, lane, a, b in before]
    assert mine(ed) == before + shifted and done["skipped"] == 0
    assert [ed.state(PATH)["items"][n]["start"] for n in done["ids"]] == [81, 82, 83.25]
    ed.undo(PATH)
    assert mine(ed) == before


def test_the_copy_is_the_block_as_it_was_and_changes_on_its_own(ed):
    n = chorus(ed)[0]
    ed.set_item(PATH, n, solo=True, gain=0.4)
    ed.copy_items(PATH, [n])
    ed.set_item(PATH, n, gain=1.0)
    new = ed.paste_items(PATH, 81)["ids"][0]
    item = ed.state(PATH)["items"][new]
    assert item["solo"] and item["gain"] == 0.4
    ed.set_item(PATH, new, solo=False)
    assert ed.state(PATH)["items"][n]["solo"]
    assert ed.paste_items(PATH, 97)["ids"] and ed.state(PATH)["items"][-1]["solo"]      # pasted twice: still the copy


def test_blocks_keep_their_place_in_the_bar(ed):
    off = record(ed, "a", 33.5, 35, "Rec 2")
    ed.copy_items(PATH, [off])
    assert mine(ed)[0][2] == 33.5 and pasted(ed, 81.2) == [81.5]
    early = record(ed, "a", 48.95, 52, "Rec 2")                         # pressed a moment before bar 49
    ed.copy_items(PATH, [early])
    assert pasted(ed, 97) == pytest.approx([96.95])


def test_copied_from_a_part_the_empty_bars_at_its_start_stay(ed):
    n = record(ed, "a", 35, 37, "Rec 2")
    ed.copy_items(PATH, [n], anchor=33)
    assert pasted(ed, 81) == [83]


def test_without_a_place_the_copy_goes_right_after_the_original(ed):
    ids = chorus(ed)
    ed.copy_items(PATH, ids)
    assert pasted(ed) == [37, 38, 39.25]


def test_what_does_not_fit_is_left_out_and_said(ed):
    a, b = record(ed, "a", 33, 35, "Rec 2"), record(ed, "s", 45, 49, "Rec 2")
    ed.copy_items(PATH, [a, b])
    done = ed.paste_items(PATH, 101)                                    # the second would end at 117
    assert len(done["ids"]) == 1 and done["skipped"] == 1 and "w utworze" in done["why"]
    count = len(mine(ed))
    ed.copy_items(PATH, [b])
    with pytest.raises(EditorError, match="w utworze"):
        ed.paste_items(PATH, 105)
    assert len(mine(ed)) == count
    ed.undo(PATH)                                                       # the refused paste is no step: this undoes the first
    assert len(mine(ed)) == 2


def test_a_strobe_is_pasted_right_after_another(ed):
    ed.set_lanes(PATH, {})
    strobe = record(ed, "c", 20, 20.5, "Rec 3")
    colour = record(ed, "a", 20, 22, "Rec 2")
    ed.copy_items(PATH, [strobe, colour])
    done = ed.paste_items(PATH, 21)
    assert len(done["ids"]) == 2 and done["skipped"] == 0


def test_a_pasted_strobe_leaves_an_automatic_one_nearby_alone(ed):
    strobe = record(ed, "c", 20, 20.25, "Rec 3")
    ed.show(PATH).items.append(Item("auto", "strobe", 81, 81.25, {"fixtures": ["cob_1"], "hz": 8.0}))
    ed.copy_items(PATH, [strobe])
    done = ed.paste_items(PATH, 80)
    items = ed.show(PATH).items
    assert [items[n].start_bar for n in done["ids"]] == [80] and items[done["ids"][0]].layer == "reczne"
    assert any(i.layer == "auto" and i.effect == "strobe" and i.start_bar == 81 for i in items)


def test_paste_into_another_track(ed):
    ed.copy_items(PATH, chorus(ed))
    ed.paste_items(OTHER, 17)
    assert [i[2] for i in mine(ed, OTHER)] == [17, 18, 19.25] and len(mine(ed)) == 3


def test_only_your_blocks_and_only_real_ones(ed):
    auto = next(n for n, i in enumerate(ed.show(PATH).items) if i.layer == "auto")
    n = chorus(ed)[0]
    with pytest.raises(EditorError, match="automat"):
        ed.copy_items(PATH, [n, auto])
    with pytest.raises(EditorError, match="automat"):
        ed.move_items(PATH, [n, auto], 1)
    for wrong in ([], None, [n, 99999], [n, True], "abc"):
        for do in (lambda: ed.copy_items(PATH, wrong), lambda: ed.move_items(PATH, wrong, 1), lambda: ed.delete_items(PATH, wrong)):
            with pytest.raises(EditorError):
                do()
    with pytest.raises(EditorError, match="skopiuj"):
        ed.paste_items(PATH, 81)
    ed.copy_items(PATH, [n])
    for at in (float("nan"), "x", True):
        with pytest.raises(EditorError):
            ed.paste_items(PATH, at)


def test_move_and_delete_together(ed):
    ids = chorus(ed)
    before = mine(ed)
    ed.move_items(PATH, ids, 0.25)
    assert [i[2:] for i in mine(ed)] == [(a + 0.25, b + 0.25) for *_, a, b in before]
    ed.undo(PATH)
    assert mine(ed) == before
    with pytest.raises(EditorError, match="w utworze"):
        ed.move_items(PATH, ids, 100)
    with pytest.raises(EditorError):
        ed.move_items(PATH, ids, float("inf"))
    assert mine(ed) == before
    ed.delete_items(PATH, [ids[0], ids[2], ids[0]])
    assert [i[1] for i in mine(ed)] == ["Rec 1"]
    ed.undo(PATH)
    assert mine(ed) == before


def test_moving_two_strobes_together_does_not_make_them_collide(ed):
    a, b = record(ed, "c", 20, 20.25, "Rec 3"), record(ed, "c", 29, 29.25, "Rec 3")
    ed.move_items(PATH, [a, b], 9)                                      # the first lands where the second was
    assert [i[2] for i in mine(ed)] == [29, 38]


def test_over_http(ed):
    from lightshow.live import make_live_server
    ids = chorus(ed)
    ed.live._editor = ed
    server = make_live_server(ed.live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(url, **body):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{url}", json.dumps({"path": PATH} | body).encode(),
                                         {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
    try:
        assert post("/editor/items/copy", ids=ids) == (200, {"ok": True, "count": 3})
        code, done = post("/editor/items/paste", at=81)
        assert code == 200 and len(done["ids"]) == 3 and done["skipped"] == 0
        assert post("/editor/items/move", ids=done["ids"], delta=1)[0] == 200
        assert post("/editor/items/delete", ids=done["ids"])[0] == 200 and len(mine(ed)) == 3
        assert post("/editor/items/move", ids=ids)[0] == 400 and post("/editor/items/paste", at="x")[0] == 400
    finally:
        server.shutdown(); server.server_close()
