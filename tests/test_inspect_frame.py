from urllib.parse import urlencode
from urllib.request import urlopen
import json
import threading

from lightshow.engine import render
from lightshow.inspect_frame import inspect_frame
from lightshow.live import make_live_server
from lightshow.rig import Fixture, Rig
from lightshow.show import Grid, Item, Show


KEY = "par_rgb_a"


def small_show():
    rig = Rig({KEY: Fixture(KEY, "par", 1, (0, 0, 1), {"intensity": 1}, True)}, {}, {})
    show = Show({}, Grid(120, 0), [
        Item("auto", "hit", 1, 8, {"fixtures": [KEY], "level": 1, "color": "#ffffff"}),
        Item("reczne", "hit", 3, 5, {"fixtures": [KEY], "level": .25, "color": "#2244ff",
                                          "lane": "Z SoundSwitcha"}),
        Item("reczne", "blackout", 4, 5, {}),
    ])
    return show, rig


def test_inspector_labels_import_and_blackout_and_compares_same_bar():
    show, rig = small_show()
    full = inspect_frame(show, rig, 3.5, KEY)
    assert full["fixture"]["intensity"] == .25
    assert full["trace"][-1]["label"] == "Z SoundSwitcha"
    assert full["trace"][-1]["changes"]["intensity"] == [1, .25]
    without_import = inspect_frame(show, rig, 3.5, KEY, "import")
    assert without_import["fixture"]["intensity"] == 1
    assert inspect_frame(show, rig, 3.5, KEY, "auto")["fixture"]["intensity"] == .25
    blackout = inspect_frame(show, rig, 4.5, KEY, "import")
    assert blackout["trace"][-1]["effect"] == "blackout"
    assert blackout["fixture"]["intensity"] == 0
    assert render(show, rig, show.grid.seconds_at(3.5))[KEY].intensity == .25


def test_inspector_uses_local_editor_frame(tmp_path):
    from conftest import MOVE
    from lightshow.live import Live
    from lightshow.show import load_show

    show = load_show(MOVE)
    rig = Rig.load()
    live = Live(show, rig, rig.cal)
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    # A cached show as already selected in the editor, without reading or scanning audio.
    live.track_shows[show.track["path"]] = show
    server = make_live_server(live, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        query = urlencode({"bar": 9, "key": KEY})
        with urlopen(f"http://127.0.0.1:{server.server_port}/editor/inspect?{query}", timeout=5) as response:
            data = json.loads(response.read())
        assert data["key"] == KEY and data["bar"] == 9
        assert live.proposal_preview is None
        assert not live.shows_dir.exists()
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
