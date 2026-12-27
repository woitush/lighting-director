import json

import pytest

from lightshow.analysis import track_slug
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.proposals import Library
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show, save_show
from lightshow.vdj_db import Track

PATH = r"H:\Kometa - ZABAWA.mp3"
GRID = Grid(bpm=150.0, first_beat=0.0)


@pytest.fixture
def lib(tmp_path):
    rig = Rig.load()
    tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(100), [(GRID.seconds_at(33), GRID.seconds_at(65))], PATH)}
    return Library(tracks, tmp_path / "shows", tmp_path / "analysis", rig, autoloop_bank())


def test_list_and_describe_tracks(lib):
    assert lib.list_tracks("zabawa")[0]["name"] == "Kometa - ZABAWA.mp3"
    info = lib.describe(PATH)
    assert info["bpm"] == 150.0 and [s["kind"] for s in info["sections"]][4] == "drop"
    assert info["saved"] is False and info["proposal"] is None


def test_a_proposal_never_touches_your_show(lib, tmp_path):
    mine = Show({"path": PATH, "style": "disco"}, GRID, [Item("reczne", "hit", 1, 2, {"fixtures": ["cob_1"]})])
    target = tmp_path / "shows" / f"{track_slug(PATH)}.json"
    save_show(mine, target)
    before = target.read_text(encoding="utf-8")
    result = lib.propose(PATH, note="mocniejszy drop", style="bigroom",
                         items=[{"effect": "hit", "start_bar": 65, "end_bar": 65.5, "params": {"fixtures": ["cob_1", "cob_2"]}}])
    assert result["ok"] and target.read_text(encoding="utf-8") == before
    proposal = lib.proposal(PATH)
    assert proposal["note"] == "mocniejszy drop"
    show = lib.proposal_show(PATH)
    assert any(i.params.get("lane") == "Agent" and i.start_bar == 65 for i in show.items)
    assert any(i.layer == "reczne" and i.params.get("fixtures") == ["cob_1"] for i in show.items)   # yours kept


def test_unsafe_proposal_is_refused(lib):
    result = lib.propose(PATH, items=[{"effect": "strobe", "start_bar": 60, "end_bar": 63,
                                       "params": {"fixtures": ["cob_1"], "hz": 10}}])
    assert not result["ok"] and "strobo" in result["errors"][0]
    assert lib.proposal(PATH) is None


def test_accept_makes_it_your_show_and_reject_throws_it_away(lib, tmp_path):
    lib.propose(PATH, style="techno", note="techno")
    lib.accept(PATH)
    assert load_show(tmp_path / "shows" / f"{track_slug(PATH)}.json").track["style"] == "techno"
    assert lib.proposal(PATH) is None
    lib.propose(PATH, style="disco")
    lib.reject(PATH)
    assert lib.proposal(PATH) is None
    assert load_show(tmp_path / "shows" / f"{track_slug(PATH)}.json").track["style"] == "techno"


def test_sections_in_a_proposal_do_not_change_your_corrections(lib, tmp_path):
    lib.propose(PATH, sections=[{"kind": "intro", "start_bar": 1, "end_bar": 49}, {"kind": "drop", "start_bar": 49, "end_bar": 100}])
    assert not (tmp_path / "analysis").exists() or not list((tmp_path / "analysis").iterdir())
    assert [s["kind"] for s in lib.proposal_show(PATH).track["sections"]] == ["intro", "drop"]


def test_mcp_lists_tools_and_calls_them(lib):
    from lightshow.mcp_server import handle
    tools = handle(lib, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"list_tracks", "describe_track", "propose_show", "preview_proposal"} <= names
    reply = handle(lib, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                         "params": {"name": "describe_track", "arguments": {"path": PATH}}})
    data = json.loads(reply["result"]["content"][0]["text"])
    assert data["bpm"] == 150.0
    init = handle(lib, {"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "lightshow"
    assert handle(lib, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_editor_previews_accepts_and_undoes_a_proposal(tmp_path):
    import threading, urllib.request
    from conftest import MOVE
    from lightshow.live import Live, make_live_server
    from lightshow.vdj_follow import Follower
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(100), [(GRID.seconds_at(33), GRID.seconds_at(65))], PATH)}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.follower, live.source = Follower(live.show.track["path"]), "vdj"
    live.follower.path = PATH
    live.library().propose(PATH, note="techno", style="techno")
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(action, body):
        req = urllib.request.Request(base + "/editor/" + action, data=json.dumps(body | {"path": PATH}).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    def state():
        return json.loads(urllib.request.urlopen(base + "/editor/state").read())
    try:
        assert state()["proposal"]["note"] == "techno" and state()["style"] == "bigroom"
        post("proposal/preview", {"on": True})
        assert live._track_show(PATH).track["style"] == "techno"          # what plays now
        assert state()["style"] == "bigroom" and state()["previewing"]      # the editor still edits yours
        post("proposal/accept", {})
        assert state()["style"] == "techno" and state()["proposal"] is None and not state()["previewing"]
        post("undo", {})
        assert state()["style"] == "bigroom"
    finally:
        live.stop()
        server.shutdown()
