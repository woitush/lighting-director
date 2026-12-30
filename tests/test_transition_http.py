import base64
import json
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest

from lightshow.analysis import Section, save_manual
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.show import Show
from lightshow.vdj_db import Track, _norm


@pytest.fixture
def review_server(tmp_path, rig):
    grid = Grid(120, 0)
    song = tmp_path / "Playlist test.wav"
    song.touch()  # manual section markers suffice; the HTTP test never decodes audio
    absent = tmp_path / "Unavailable.wav"
    playlists = tmp_path / "VirtualDJ" / "Playlists"
    playlists.mkdir(parents=True)
    (playlists / "Próba.m3u").write_text(f"{song}\n{song}\n{absent}\n", encoding="utf-8")
    live = Live(Show({"path": str(song)}, grid, []), rig, rig.cal, autoloops=autoloop_bank())
    live.vdj_docs = playlists.parent
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.tracks = {_norm(str(song)): Track(grid, grid.seconds_at(49), [], str(song))}
    sections = [Section("groove", 1, 17), Section("build", 17, 25), Section("drop", 25, 41), Section("outro", 41, 49)]
    save_manual(live.analysis_dir, str(song), sections)
    server = make_live_server(live, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", live, str(song)
    finally:
        server.shutdown()
        live.stop()
        thread.join()
        server.server_close()


def request(base, endpoint, body=None):
    headers = {"Content-Type": "application/json"} if body is not None else {}
    data = json.dumps(body).encode() if body is not None else None
    with urlopen(Request(base + endpoint, data, headers), timeout=5) as response:
        return json.load(response)


def test_playlist_proposal_frame_and_accept_go_through_editor_without_live_preview(review_server):
    base, live, song = review_server
    status_url = "/editor/playlist-review/status"
    with pytest.raises(HTTPError) as invalid:
        request(base, "/editor/playlist-review/start", {"name": "../Próba"})
    assert invalid.value.code == 400
    reply = request(base, "/editor/playlist-review/start", {"name": "Próba"})
    until = time.monotonic() + 5
    while reply["running"] and time.monotonic() < until:
        time.sleep(.025)
        reply = request(base, status_url)
    assert not reply["running"] and reply["processed"] == reply["total"] == 2
    row = next(row for row in reply["rows"] if row["path"] == song)
    assert row["windows"][0]["drop"] == 25
    version = row["proposal"]["version"]
    endpoint = "/editor/playlist-review/frame?"
    query = {"path": song, "version": version, "bar": 24.7}
    frame = request(base, endpoint + urlencode(query))
    assert frame["bar"] == query["bar"] and len(base64.b64decode(frame["dmx"])) == 512
    assert live.proposal_preview is None and live.desk_path is None
    assert not live.library()._saved(song).exists()
    with pytest.raises(HTTPError) as stale:
        request(base, endpoint + urlencode(query | {"version": "stale"}))
    assert stale.value.code == 409
    skipped = request(base, "/editor/playlist-review/skip", {"name": "Próba", "path": song})
    row = next(row for row in skipped["rows"] if row["path"] == song)
    assert row["status"] == "skipped" and row["proposal"]["version"] == version
    request(base, "/editor/proposal/accept", {"path": song, "version": version})
    assert live.library()._saved(song).exists()
    row = next(row for row in request(base, status_url)["rows"] if row["path"] == song)
    assert row["status"] == "accepted" and row["proposal"] is None
    assert request(base, endpoint + urlencode(query | {"version": "original"}))["dmx"] == frame["dmx"]


def test_template_http_preview_apply_and_undo(review_server):
    base, live, song = review_server
    from lightshow.show import Item

    show = live.editor().show(song)
    look = Item("reczne", "hit", 24, 24.5, {"fixtures": ["cob_1"], "color": "#33ffff", "level": .7, "lane": "Rec 3"})
    show.items.append(look)
    prefix = "/editor/rezyseria/"
    saved = request(base, prefix + "template/save", {"path": song, "name": "Cichy build", "start": 21, "drop": 25, "end": 29})
    template = saved["template"]
    assert request(base, prefix + "templates")["templates"] == [template]
    body = {"path": song, "template": template["id"], "start": 30, "drop": 34, "end": 38, "bar": 33.2}
    result = request(base, prefix + "template/apply", body | {"action": "preview"})
    assert result["inserted"] >= 1 and not live.library()._saved(song).exists()
    request(base, prefix + "template/apply", body | {"action": "apply", "token": result["token"]})
    assert any(item.start_bar == 33 and item.effect == "hit" and item.layer == "reczne" for item in show.items)
    request(base, "/editor/undo", {"path": song})
    assert look in show.items and not any(item.start_bar == 33 and item.layer == "reczne" for item in show.items)
