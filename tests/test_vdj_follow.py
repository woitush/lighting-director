import pytest

from conftest import MOVE
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.vdj_follow import Follower, connect, same_track

TRACK = r"H:\Zespol Probny - Utwor (Remix).mp3"


def sysex(deck, path):
    return bytes([0xF0, 0x7D, deck]) + path.ljust(120)[:120].encode("ascii") + b"\xF7"


def send_time(feed_short, base, seconds, t):
    ms = round(seconds * 1000)
    for i in (2, 1, 0):                         # VirtualDJ's order: highest part first
        feed_short(0xB0, base + i, (ms >> (7 * i)) & 0x7F, t)


def load(follower, deck=1, path=TRACK, playing=True, audible=True, t=0.0):
    base = 0x10 * deck
    follower.feed.sysex(sysex(deck, path), t)
    follower.feed.short(0x90, base, 127 if playing else 0, t)
    follower.feed.short(0x90, base + 1, 127 if audible else 0, t)


def test_a_path_cut_right_after_a_space_is_still_the_track():
    """VirtualDJ cuts at 120 characters; when the 120th is a space it arrives as 119."""
    long = "H:\\Mashups\\" + "Pierwszy x Drugi x Trzeci Utwor Naraz (Mashup) " * 3 + ".mp3"
    long = long[:119] + " " + long[120:]                       # the 120th character is a space
    assert same_track(long[:120].rstrip(), long)
    assert not same_track(long[:110].rstrip(), long)          # shorter than cut: another path


def test_same_track_ignores_case_slashes_and_truncation():
    assert same_track(TRACK.lower().replace("\\", "/"), TRACK)
    long = "H:\\" + "x" * 150 + ".mp3"
    assert same_track(long[:120], long)              # VirtualDJ sends at most 120 characters
    assert not same_track(r"H:\Zespol Probny - Utwor.mp3", TRACK)
    assert not same_track(None, TRACK)


OTHER = r"H:\Inny utwor.mp3"


def test_nothing_loaded_pauses_where_it_is():
    f = Follower(TRACK)
    assert f.follow(now=0.0, predicted=12.0) == (12.0, False)
    assert f.path is None


def test_another_track_on_air_drives_the_clock():
    f = Follower(TRACK)
    load(f, path=OTHER)
    send_time(f.feed.short, 0x10, 30.0, 0.0)
    assert f.follow(now=0.0, predicted=12.0) is None             # a jump: wait for a second reading
    send_time(f.feed.short, 0x10, 30.05, 0.05)
    assert f.follow(now=0.05, predicted=12.0) == (pytest.approx(30.05), True)
    assert f.path == OTHER and not f.on_show_track()


def test_track_on_air_wins_over_the_show_track_in_headphones():
    f = Follower(TRACK)
    load(f, deck=1, audible=False)
    load(f, deck=2, path=OTHER)
    send_time(f.feed.short, 0x10, 80.0, 0.0)
    send_time(f.feed.short, 0x20, 20.0, 0.0)
    assert f.follow(now=0.0, predicted=20.0) == (pytest.approx(20.0), True)
    assert f.path == OTHER


def test_show_track_is_followed_when_nothing_is_on_air():
    f = Follower(TRACK)
    load(f, deck=1, playing=False)
    load(f, deck=2, path=OTHER, playing=False)
    send_time(f.feed.short, 0x10, 5.0, 0.0)
    send_time(f.feed.short, 0x20, 9.0, 0.0)
    assert f.follow(now=0.0, predicted=5.0) == (pytest.approx(5.0), False)
    assert f.on_show_track()


def test_jump_needs_a_second_reading_to_count():
    f = Follower(TRACK)
    load(f)
    send_time(f.feed.short, 0x10, 30.0, 0.0)
    assert f.follow(now=0.0, predicted=0.0) is None            # one reading could be half-sent digits
    send_time(f.feed.short, 0x10, 30.05, 0.05)
    assert f.follow(now=0.05, predicted=0.0) == (pytest.approx(30.05), True)


def test_one_garbled_reading_is_never_applied():
    f = Follower(TRACK)
    load(f)
    send_time(f.feed.short, 0x10, 40.0 - 16.384, 1.0)          # low digits wrapped before the high ones
    assert f.follow(now=1.0, predicted=40.0) is None
    send_time(f.feed.short, 0x10, 40.02, 1.02)
    assert f.follow(now=1.02, predicted=40.02) == (pytest.approx(40.02), True)


def test_normal_progress_is_taken_at_once():
    f = Follower(TRACK)
    load(f)
    send_time(f.feed.short, 0x10, 50.1, 2.0)
    assert f.follow(now=2.0, predicted=50.0) == (pytest.approx(50.1), True)


def test_track_cued_in_headphones_does_not_drive_the_lights():
    f = Follower(TRACK)
    load(f, deck=2, audible=False)
    send_time(f.feed.short, 0x20, 10.0, 0.0)
    assert f.follow(now=0.0, predicted=10.0) == (pytest.approx(10.0), False)


def test_deck_on_air_wins_when_both_have_the_track():
    f = Follower(TRACK)
    load(f, deck=1, audible=False)
    load(f, deck=2, audible=True)
    send_time(f.feed.short, 0x10, 80.0, 0.0)
    send_time(f.feed.short, 0x20, 20.0, 0.0)
    assert f.follow(now=0.0, predicted=20.0) == (pytest.approx(20.0), True)


def test_note_when_a_deck_plays_but_its_file_is_unknown():
    f = Follower(TRACK)
    assert f.note() is None
    send_time(f.feed.short, 0x10, 30.0, 0.0)                    # program started after the track was loaded
    assert "załaduj" in f.note()
    load(f)
    assert f.note() is None


def test_live_event_carries_the_note():
    import json
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    on_short, _ = connect(live, Follower(live.show.track["path"]))
    send_time(on_short, 0x10, 30.0, 0.0)
    assert "załaduj" in json.loads(live.event(0.0, None))["note"]


def test_page_does_not_report_position_when_virtualdj_drives():
    import json, threading, urllib.error, urllib.request
    from lightshow.live import make_live_server
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    connect(live, Follower(live.show.track["path"]))
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        info = json.loads(urllib.request.urlopen(base + "/live/info").read())
        assert info["source"] == "vdj"
        req = urllib.request.Request(base + "/live/transport", data=b'{"t": 5, "playing": true}', method="POST",
                                     headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(req)
        assert error.value.code == 409
        assert not live.transport.playing
    finally:
        live.stop()
        server.shutdown()


def test_connect_moves_the_live_transport():
    rig = Rig.load()
    clock = [0.0]
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", clock=lambda: clock[0])
    on_short, on_sysex = connect(live, Follower(live.show.track["path"]))
    assert live.source == "vdj"
    on_sysex(sysex(1, TRACK), 0.0)
    on_short(0x90, 0x10, 127, 0.0)
    on_short(0x90, 0x11, 127, 0.0)
    send_time(on_short, 0x10, 60.0, 0.0)
    send_time(on_short, 0x10, 60.02, 0.02)
    clock[0] = 0.52
    assert live.transport.playing
    assert live.transport.position(0.52) == pytest.approx(60.52)
    on_short(0x80, 0x10, 0, 0.6)                               # pause in VirtualDJ
    assert not live.transport.playing
