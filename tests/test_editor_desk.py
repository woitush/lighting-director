"""The editor's own player ("deck Edycji"): it drives the lights and recording while it reports,
VirtualDJ playing on air always wins, and key auditions light the stage without recording."""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.engine import render, to_dmx
from lightshow.grid import Grid
from lightshow.live import DESK_STALE_S, Live, make_live_server
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.vdj_db import Track
from lightshow.vdj_follow import Follower

PATH = r"H:\Pietro - NOKTURN (Extended).mp3"
GRID = Grid(bpm=128.0, first_beat=0.0)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def live(tmp_path):
    rig = Rig.load()
    clock = Clock()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", clock=clock, autoloops=autoloop_bank())
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(107), [(GRID.seconds_at(49), GRID.seconds_at(65))], PATH)}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.follower, live.source = Follower(live.show.track["path"]), "vdj"
    live.test_clock = clock
    return live


def desk(live, bar, playing=True):
    live.set_desk(PATH, GRID.seconds_at(bar), playing, live.clock())


def sim(live):
    return live.frames(live.clock())[0]


def show_frame(live, bar):
    show = live.editor().show(PATH)
    return to_dmx(render(show, live.rig, GRID.seconds_at(bar)), live.rig, live.sim_cal)


def test_desk_drives_the_lights_and_recording_while_it_reports(live):
    desk(live, 40, playing=False)
    assert live.desk_active(live.clock())
    assert sim(live) == show_frame(live, 40)                     # paused: the show where the playhead stands
    event = json.loads(live.event(live.clock(), None))
    assert event["desk"]["name"] == "Pietro - NOKTURN (Extended).mp3" and event["desk"]["playing"] is False
    assert event["bar"] == pytest.approx(40)


def test_desk_goes_stale_after_three_seconds(live):
    desk(live, 40)
    live.test_clock.now += DESK_STALE_S + 0.1
    assert not live.desk_active(live.clock())
    assert json.loads(live.event(live.clock(), None))["desk"] is None


def test_virtualdj_on_air_wins_over_a_paused_desk(live):
    desk(live, 40, playing=False)
    deck = live.follower.feed.decks[1]
    deck.path, deck.playing, deck.audible = r"H:\Other.mp3", True, True
    assert live.vdj_on_air() and not live.desk_active(live.clock())
    event = json.loads(live.event(live.clock(), None))
    assert event["desk"] is None and event["vdj_on_air"] is True
    deck.audible = False                                         # cued in headphones only: the desk keeps the lights
    assert live.desk_active(live.clock())


@pytest.fixture
def http(live):
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    live.stop()
    server.shutdown()


def post(base, path, body):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req).read())


def play_on(live, http, path, from_bar, to_bar):
    """The editor's player plays on, reporting every half second like the page does."""
    t, end = GRID.seconds_at(from_bar), GRID.seconds_at(to_bar)
    while t < end - 1e-9:
        step = min(0.5, end - t)
        live.test_clock.now += step
        t += step
        post(http, "/editor/transport", {"path": path, "t": t, "playing": True})


def code_of(call):
    with pytest.raises(urllib.error.HTTPError) as error:
        call()
    return error.value.code


def test_recording_takes_the_bar_from_the_desk_and_is_refused_on_pause(live, http):
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(17), "playing": True})
    post(http, "/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    play_on(live, http, PATH, 17, 25)
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(25), "playing": False})
    post(http, "/editor/stop", {"path": PATH})
    items = [i for i in live.editor().show(PATH).items if i.layer == "reczne"]
    assert [(i.start_bar, round(i.end_bar)) for i in items] == [(17.0, 25)]
    assert code_of(lambda: post(http, "/editor/rec", {"path": PATH, "key": "w", "lane": "Rec 1"})) == 409
    state = json.loads(urllib.request.urlopen(http + "/editor/state?path=" + urllib.parse.quote(PATH)).read())
    assert state["desk_here"] is True


def test_transport_rejects_unknown_tracks_and_bad_times(live, http):
    assert code_of(lambda: post(http, "/editor/transport", {"path": r"H:\Not known.mp3", "t": 1, "playing": True})) == 404
    assert code_of(lambda: post(http, "/editor/transport", {"path": PATH, "t": "x", "playing": True})) == 400
    assert code_of(lambda: post(http, "/editor/transport", {"path": PATH, "t": -1, "playing": True})) == 400
    post(http, "/editor/transport", {"path": PATH, "t": 3, "playing": True})
    post(http, "/editor/transport", {"release": True})
    assert not live.desk_active(live.clock())
    live.local_addresses = ()
    assert code_of(lambda: post(http, "/editor/transport", {"path": PATH, "t": 3, "playing": True})) == 403


def test_audio_serves_only_database_files_with_ranges(live, http, tmp_path):
    song = tmp_path / "song.mp3"
    song.write_bytes(bytes(range(256)) * 4)
    path = str(song)
    live.tracks[path.lower()] = Track(GRID, 60.0, [], path)
    url = http + "/editor/audio?path=" + urllib.parse.quote(path)
    whole = urllib.request.urlopen(url)
    assert whole.status == 200 and len(whole.read()) == 1024 and whole.headers["Content-Type"] == "audio/mpeg"
    part = urllib.request.urlopen(urllib.request.Request(url, headers={"Range": "bytes=10-19"}))
    assert part.status == 206 and part.read() == bytes(range(10, 20)) and part.headers["Content-Range"] == "bytes 10-19/1024"
    other = tmp_path / "secret.mp3"
    other.write_bytes(b"x")
    for bad in (str(other), path + r"\..\secret.mp3"):
        assert code_of(lambda: urllib.request.urlopen(http + "/editor/audio?path=" + urllib.parse.quote(bad))) == 404
    live.local_addresses = ()
    assert code_of(lambda: urllib.request.urlopen(url)) == 403


def audition(live, key, down=True):
    live.audition_key(PATH, key, down, live.clock())


def test_audition_lights_a_key_on_a_paused_desk_without_recording(live, tmp_path):
    desk(live, 40, playing=False)
    plain = sim(live)
    items = len(live.editor().show(PATH).items)
    audition(live, "k")                                          # Deep Red on the heads
    lit = sim(live)
    assert lit != plain
    assert len(live.editor().show(PATH).items) == items and not (tmp_path / "shows").exists()
    audition(live, "k", down=False)                              # a latched key stays after release
    assert sim(live) == lit


def test_audition_hold_ends_on_release_and_by_its_limit(live):
    from lightshow.editor import HOLD_MAX_BARS
    desk(live, 40, playing=False)
    plain = sim(live)
    audition(live, "v")                                          # blackout, held
    assert sim(live) != plain
    audition(live, "v", down=False)
    assert sim(live) == plain
    audition(live, "v")
    live.test_clock.now += HOLD_MAX_BARS * GRID.seconds_per_bar + 0.1
    desk(live, 40, playing=False)                                # the desk keeps reporting
    assert sim(live) == plain                                    # a held key never outlives its limit


def test_audition_latch_replaces_its_group_only(live):
    desk(live, 40, playing=False)
    audition(live, "k"); audition(live, "1")                     # heads Deep Red, pars Ice Blue
    both = sim(live)
    audition(live, "a")                                          # heads Ice Blue: the pars stay
    assert set(live.audition) == {"colors", "par_colors"}
    assert live.audition["colors"][0].params["palette"] == "Ice Blue"
    assert sim(live) != both


def test_audition_clears_on_track_change_and_when_stale(live, tmp_path):
    from lightshow.live import AUDITION_STALE_S
    desk(live, 40, playing=False)
    audition(live, "k")
    other = r"H:\Other.mp3"
    live.tracks[other.lower()] = Track(GRID, 200.0, [], other)
    live.set_desk(other, 10.0, False, live.clock())
    assert live.audition == {}
    desk(live, 40, playing=False)
    audition(live, "k")
    live.test_clock.now += AUDITION_STALE_S + 0.1
    live.frames(live.clock())
    assert live.audition == {}
    desk(live, 40, playing=False)
    audition(live, "k")
    live.clear_audition()
    assert live.audition == {}


def test_http_audition_needs_the_desk_on_that_track(live, http):
    assert code_of(lambda: post(http, "/editor/audition", {"path": PATH, "key": "k", "down": True})) == 409
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": False})
    post(http, "/editor/audition", {"path": PATH, "key": "k", "down": True})
    assert "colors" in live.audition
    assert code_of(lambda: post(http, "/editor/audition", {"path": PATH, "key": "?", "down": True})) == 400
    post(http, "/editor/audition", {"clear": True})
    assert live.audition == {}


def test_audition_strobe_starts_again_at_once_and_ends_when_its_release_never_comes(live):
    from lightshow.show import STROBE_HOLD_SECONDS
    desk(live, 40)
    for _ in range(3):
        audition(live, "c"); audition(live, "c", down=False)
    audition(live, "c")
    start = live.clock()
    while live.clock() - start < STROBE_HOLD_SECONDS - 1:
        live.test_clock.now += 0.5
        desk(live, 40)
        sim(live)
    assert "c" in live.audition
    live.test_clock.now += 2
    desk(live, 40)
    sim(live)
    assert "c" not in live.audition


def test_a_broken_show_on_the_desk_never_stops_the_lights(live, monkeypatch):
    import lightshow.live as live_module
    desk(live, 40, playing=False)
    def boom(*args, **kwargs):
        raise KeyError("par_colors")
    monkeypatch.setattr(live_module, "render", boom)
    sim(live)                                                    # must not raise


def test_http_audition_without_a_show_is_a_clear_refusal(live, http, monkeypatch):
    from lightshow.editor import EditorError
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": False})
    def no_show(path):
        raise EditorError("ten utwór nie ma siatki beatów")
    monkeypatch.setattr(live.editor(), "show", no_show)
    assert code_of(lambda: post(http, "/editor/audition", {"path": PATH, "key": "k", "down": True})) == 409


def test_a_jump_of_the_desk_while_recording_ends_the_open_blocks_where_the_music_was(live, http):
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": True})
    post(http, "/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    play_on(live, http, PATH, 40, 44)
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(33), "playing": True})   # ⏪ to listen again
    post(http, "/editor/rec", {"path": PATH, "key": "w", "lane": "Rec 1", "quantize": 1})        # a new idea at 33
    play_on(live, http, PATH, 33, 36)
    post(http, "/editor/stop", {"path": PATH})
    items = sorted((i.start_bar, round(i.end_bar, 2), i.params["label"]) for i in live.editor().show(PATH).items
                   if i.layer == "reczne")
    assert [(a, b) for a, b, _ in items] == [(33.0, 36.0), (40.0, 44.0)]


def test_changing_the_track_while_recording_ends_the_open_blocks_of_the_old_one(live, http):
    other = r"H:\Other.mp3"
    live.tracks[other.lower()] = Track(GRID, 200.0, [], other)
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": True})
    post(http, "/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    play_on(live, http, PATH, 40, 42)
    post(http, "/editor/transport", {"path": other, "t": 0.0, "playing": False})
    assert not [k for k in live.editor().open if k[0] == PATH]
    (item,) = [i for i in live.editor().show(PATH).items if i.layer == "reczne"]
    assert (item.start_bar, round(item.end_bar, 2)) == (40.0, 42.0)


def idle_for(live, seconds, bar=40, playing=False):
    """The page keeps reporting every half second, but nobody touches Edycja."""
    end = live.clock() + seconds
    while live.clock() < end:
        live.test_clock.now += 0.5
        live.set_desk(PATH, GRID.seconds_at(bar), playing, live.clock())


def recorded_from_40_to_44(live, http):
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": True})
    post(http, "/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    play_on(live, http, PATH, 40, 44)
    live.follower.path = r"H:\Other.mp3"                             # VirtualDJ stands on another track


def one_block(live):
    (item,) = [i for i in live.editor().show(PATH).items if i.layer == "reczne"]
    return item.start_bar, round(item.end_bar, 2)


def test_closing_the_window_while_recording_ends_the_block_where_the_music_was(live, http):
    recorded_from_40_to_44(live, http)
    post(http, "/editor/transport", {"release": True})
    assert not live.editor().open and one_block(live) == (40.0, 44.0)


def test_stop_ends_the_block_also_after_a_long_pause(live, http):
    recorded_from_40_to_44(live, http)
    idle_for(live, 25.0, bar=44)
    assert not live.desk_active(live.clock())
    post(http, "/editor/stop", {"path": PATH})
    assert not live.editor().open and one_block(live) == (40.0, 44.0)


def test_cutting_takes_out_the_blocks_it_copied_in_one_step(live, http):
    desk(live, 40, playing=False)
    for a, b in ((8, 12), (20, 24)):
        post(http, "/editor/fade/add", {"path": PATH, "start": a, "end": b, "from": 1, "to": 0})
    first = next(n for n, i in enumerate(live.editor().show(PATH).items) if i.start_bar == 8 and i.layer == "reczne")
    assert post(http, "/editor/items/copy", {"path": PATH, "ids": [first], "cut": True})["count"] == 1
    assert one_block(live) == (20.0, 24.0) and len(live.editor().clipboard["items"]) == 1
    post(http, "/editor/undo", {"path": PATH})
    assert len([i for i in live.editor().show(PATH).items if i.layer == "reczne"]) == 2


def test_a_paused_desk_lets_go_of_the_lights_after_twenty_idle_seconds(live):
    from lightshow.live import DESK_IDLE_S
    assert DESK_IDLE_S == 20.0
    live.set_desk(PATH, GRID.seconds_at(40), False, live.clock(), touch=True)
    idle_for(live, DESK_IDLE_S - 1)
    assert live.desk_active(live.clock())
    idle_for(live, 1.5)
    assert not live.desk_active(live.clock())                    # VirtualDJ has the lights again
    assert json.loads(live.event(live.clock(), None))["desk"] is None


def test_a_key_or_a_touch_takes_the_lights_back(live):
    from lightshow.live import DESK_IDLE_S
    live.set_desk(PATH, GRID.seconds_at(40), False, live.clock(), touch=True)
    idle_for(live, DESK_IDLE_S + 1)
    audition(live, "k")                                          # the first key brings the stage back
    assert live.desk_active(live.clock()) and "colors" in live.audition
    idle_for(live, DESK_IDLE_S + 1)
    assert not live.desk_active(live.clock())
    live.set_desk(PATH, GRID.seconds_at(40), False, live.clock(), touch=True)   # Space, a click on the ruler
    assert live.desk_active(live.clock())


def test_a_playing_desk_never_goes_idle(live):
    from lightshow.live import DESK_IDLE_S
    live.set_desk(PATH, GRID.seconds_at(40), True, live.clock(), touch=True)
    t = GRID.seconds_at(40)
    for _ in range(int((DESK_IDLE_S + 10) / 0.5)):
        live.test_clock.now += 0.5; t += 0.5
        live.set_desk(PATH, t, True, live.clock())
    assert live.desk_active(live.clock())


def test_http_transport_passes_the_touch(live, http):
    from lightshow.live import DESK_IDLE_S
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": False, "touch": True})
    idle_for(live, DESK_IDLE_S + 1)
    assert not live.desk_active(live.clock())
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": False, "touch": True})
    assert live.desk_active(live.clock())


def test_http_key_after_idling_takes_the_lights_back(live, http):
    from lightshow.live import DESK_IDLE_S
    post(http, "/editor/transport", {"path": PATH, "t": GRID.seconds_at(40), "playing": False, "touch": True})
    idle_for(live, DESK_IDLE_S + 1)
    sim(live)
    post(http, "/editor/audition", {"path": PATH, "key": "a", "down": True})
    assert live.desk_active(live.clock())


def test_wave_only_for_database_files(live, http, tmp_path):
    import numpy as np
    import soundfile as sf
    song = tmp_path / "song.wav"
    sf.write(str(song), (0.5 * np.sin(np.arange(44100) * 0.01)).astype("float32"), 44100)
    path = str(song)
    live.tracks[path.lower()] = Track(GRID, 60.0, [], path)
    got = json.loads(urllib.request.urlopen(http + "/editor/wave?path=" + urllib.parse.quote(path)).read())
    assert got["wave"]["n"] == 150 and got["wave"]["rate"] == 150
    other = tmp_path / "secret.wav"
    other.write_bytes(song.read_bytes())
    assert code_of(lambda: urllib.request.urlopen(http + "/editor/wave?path=" + urllib.parse.quote(str(other)))) == 404
