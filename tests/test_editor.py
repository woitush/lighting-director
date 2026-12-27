import json

import pytest

from conftest import MOVE
from lightshow.analysis import Section, track_slug
from lightshow.autoloops_bank import autoloop_bank
from lightshow.editor import ACTIONS, Editor, EditorError
from lightshow.effects import PARS
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import load_show
from lightshow.vdj_db import Track

PATH = r"H:\Pietro - NOKTURN (Extended).mp3"
GRID = Grid(bpm=128.0, first_beat=0.0)


@pytest.fixture
def ed(tmp_path):
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank())
    live.tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(107), [(GRID.seconds_at(49), GRID.seconds_at(65))])}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    return Editor(live)


def manual(ed, lane=None):
    return [i for i in ed.show(PATH).items if i.layer == "reczne" and (lane is None or i.params["lane"] == lane)]


def rec(ed, key, bar, down=True, **kw):
    return ed.press(PATH, key, bar, down, lane=kw.pop("lane", ACTIONS[key]["default_lane"]), **kw)


def test_taps_on_a_lane_follow_each_other_and_the_pass_is_saved(ed, tmp_path):
    rec(ed, "q", 17)
    rec(ed, "w", 33)
    ed.stop(PATH, 49)
    items = manual(ed, "Rec 1")
    assert [(i.effect, i.start_bar, i.end_bar) for i in items] == [("move", 17, 33), ("move", 33, 49)]
    assert items[1].params["motion"] == "wave"
    assert (tmp_path / "shows" / f"{track_slug(PATH)}.json").is_file()


def test_hold_lasts_from_press_to_release(ed):
    rec(ed, "z", 65)
    rec(ed, "z", 65.5, down=False)
    (item,) = manual(ed, "Rec 3")
    assert (item.effect, item.start_bar, item.end_bar) == ("hit", 65, 65.5)


def test_quantize_to_the_beat(ed):
    rec(ed, "a", 17.1, quantize=1)
    ed.stop(PATH, 21)
    assert manual(ed)[0].start_bar == pytest.approx(17.0)
    rec(ed, "s", 25.13, quantize=0.25)
    ed.stop(PATH, 26)
    assert manual(ed)[1].start_bar == pytest.approx(25.125)


def test_replace_clears_the_lane_where_you_record_and_overdub_keeps_it(ed):
    # keys a, s, d = palettes 1, 2, 3: Ice Blue, Warm Amber, Pink Teal Split
    rec(ed, "a", 17); ed.stop(PATH, 33)
    rec(ed, "s", 21, mode="overdub"); ed.stop(PATH, 25)
    assert len(manual(ed, "Rec 2")) == 2
    rec(ed, "d", 19, mode="replace"); ed.stop(PATH, 23)
    spans = sorted((i.start_bar, i.end_bar, i.params["palette"]) for i in manual(ed, "Rec 2"))
    assert spans == [(17, 19, "Ice Blue"), (19, 23, "Pink Teal Split"), (23, 25, "Warm Amber"), (23, 33, "Ice Blue")]


def test_punch_in_only_records_inside_the_range(ed):
    rec(ed, "a", 10, punch=[17, 25])
    assert manual(ed) == []
    rec(ed, "a", 18, punch=[17, 25])
    ed.stop(PATH, 30)
    assert [(i.start_bar, i.end_bar) for i in manual(ed)] == [(18, 25)]


def test_undo_takes_back_the_last_change(ed):
    rec(ed, "a", 17); ed.stop(PATH, 21)
    rec(ed, "s", 21); ed.stop(PATH, 25)
    ed.undo(PATH)
    assert len(manual(ed)) == 1


def test_a_held_strobe_lasts_as_long_as_it_is_held(ed):
    rec(ed, "c", 40)
    rec(ed, "c", 44, down=False)
    (item,) = [i for i in manual(ed) if i.effect == "strobe"]
    assert (item.start_bar, item.end_bar) == (40, 44)


def test_colour_lane_changes_only_colour_and_head_lane_only_position(ed):
    show = ed.show(PATH)
    seconds = GRID.seconds_at(70)
    before = render(show, ed.live.rig, seconds)
    rec(ed, "1", 69); rec(ed, "q", 69); ed.stop(PATH, 80)
    after = render(show, ed.live.rig, seconds)
    for key in PARS:
        assert after[key].intensity == pytest.approx(before[key].intensity)
    assert any(after[k].color != before[k].color for k in PARS)
    assert after["head_1"].intensity == pytest.approx(before["head_1"].intensity)
    assert after["head_1"].target != before["head_1"].target


def test_mute_solo_and_auto_mute(ed):
    show = ed.show(PATH)
    rec(ed, "x", 70); rec(ed, "x", 71, down=False)                # pars to white on Rec 3
    seconds = GRID.seconds_at(70.5)
    assert render(show, ed.live.rig, seconds)["par_rgb_a"].color == (1.0, 1.0, 1.0)
    ed.set_lanes(PATH, {"Rec 3": {"mute": True}})
    assert render(show, ed.live.rig, seconds)["par_rgb_a"].color != (1.0, 1.0, 1.0)
    ed.set_lanes(PATH, {"Rec 3": {"mute": False}}, auto_mute=True)
    frame = render(show, ed.live.rig, seconds)
    assert frame["par_rgb_a"].intensity > 0 and frame["head_1"].intensity == 0     # only the pass is left


def test_new_sections_regenerate_the_auto_layer_and_keep_your_passes(ed, tmp_path):
    rec(ed, "a", 17); ed.stop(PATH, 21)
    ed.set_sections(PATH, [Section("intro", 1, 33), Section("drop", 33, 107)])
    show = ed.show(PATH)
    assert len(manual(ed)) == 1
    assert [s["kind"] for s in show.track["sections"]] == ["intro", "drop"]
    assert any(i.effect == "hit" and i.start_bar == 33 for i in show.items)


def test_state_lists_items_lanes_and_sections(ed):
    rec(ed, "q", 17); ed.stop(PATH, 33)
    state = ed.state(PATH)
    assert state["bpm"] == 128.0 and state["bars"] == 106
    assert [l["name"] for l in state["lanes"]] == ["Rec 1", "Rec 2", "Rec 3", "Rec 4", "Laser", "UV i dym", "Dom", "Jasność"]
    assert any(i["lane"] == "Rec 1" and i["label"] for i in state["items"])
    assert state["sections"][0]["kind"] == "intro"
    json.dumps(state)


def test_http_recording_follows_the_track_playing_in_virtualdj(ed):
    import threading, urllib.error, urllib.request
    from lightshow.live import make_live_server
    from lightshow.vdj_follow import Follower
    live = ed.live
    live.follower, live.source = Follower(live.show.track["path"]), "vdj"
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(path, body):
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())
    try:
        with pytest.raises(urllib.error.HTTPError) as nothing:
            urllib.request.urlopen(base + "/editor/state")
        assert nothing.value.code == 409                               # nothing plays yet
        live.follower.path = PATH
        live.transport.set(GRID.seconds_at(17), True, live.clock())
        post("/editor/rec", {"key": "q", "lane": "Rec 1", "quantize": 1})
        live.transport.set(GRID.seconds_at(25), True, live.clock())
        post("/editor/stop", {})
        state = json.loads(urllib.request.urlopen(base + "/editor/state").read())
        assert state["playing_here"] and [(i["start"], round(i["end"])) for i in state["items"] if i["lane"] == "Rec 1"] == [(17.0, 25)]
        live.follower.path = r"H:\Other.mp3"
        with pytest.raises(urllib.error.HTTPError) as other:
            post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1"})
        assert other.value.code == 409
        tracks = json.loads(urllib.request.urlopen(base + "/editor/tracks?q=nokturn").read())["tracks"]
        assert tracks[0]["bpm"] == 128.0 and tracks[0]["breaks"] == 1
    finally:
        live.stop()
        server.shutdown()


def test_colour_keys_carry_a_swatch_of_their_palette(ed):
    keys = ed.state(PATH)["keys"]
    assert keys["1"]["swatch"] == ["#44bfff", "#1155ff", "#00dddd"]          # Ice Blue pars, distinct colours
    assert keys["a"]["swatch"] == ["#1155ff", "#44bfff"]                     # Ice Blue heads
    assert "swatch" not in keys["q"]


def test_frame_shows_the_track_show_at_a_bar_without_virtualdj(ed):
    """The editor's stage can show the show at a bar while nothing plays (a still, for the simulator only)."""
    import base64, threading, urllib.error, urllib.request
    from lightshow.live import make_live_server
    live = ed.live
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    q = urllib.parse.quote(PATH)
    try:
        frame = json.loads(urllib.request.urlopen(f"{base}/editor/frame?path={q}&bar=40").read())
        dmx = base64.b64decode(frame["dmx"])
        assert len(dmx) == 512 and any(dmx)                     # the show lights something mid-track
        with pytest.raises(urllib.error.HTTPError) as bad:
            urllib.request.urlopen(f"{base}/editor/frame?path={q}&bar=nope")
        assert bad.value.code == 400
    finally:
        live.stop()
        server.shutdown()


def test_digit_keys_record_par_colours_on_their_own_lane(ed):
    from lightshow.effects import HEADS
    show = ed.show(PATH)
    seconds = GRID.seconds_at(20)
    before = render(show, ed.live.rig, seconds)
    rec(ed, "1", 17); ed.stop(PATH, 25)
    (item,) = manual(ed, "Rec 4")
    assert item.params["target"] == "pars" and item.params["only"] == ["color"]
    after = render(show, ed.live.rig, seconds)
    assert any(after[k].color != before[k].color for k in PARS)
    assert all(after[k].color == before[k].color for k in HEADS)


def test_letter_colour_keys_now_colour_only_heads(ed):
    from lightshow.effects import HEADS
    show = ed.show(PATH)
    seconds = GRID.seconds_at(20)
    before = render(show, ed.live.rig, seconds)
    rec(ed, "k", 17); ed.stop(PATH, 25)                            # Deep Red
    assert manual(ed, "Rec 2")[0].params["target"] == "heads"
    after = render(show, ed.live.rig, seconds)
    assert all(after[k].color == before[k].color for k in PARS)
    assert any(after[k].color != before[k].color for k in HEADS)


def test_old_show_gets_the_par_colour_lane_and_old_colour_items_stay_all(ed, tmp_path):
    from lightshow.show import Item, save_show
    from lightshow.palettes import PALETTES
    show = ed.show(PATH)
    show.track["lanes"] = [l for l in show.track["lanes"] if l["group"] != "par_colors"]
    old = Item("reczne", "palette", 17, 25, PALETTES["Deep Red"] | {"palette": "Deep Red", "lane": "Rec 2",
                                                                    "label": "Deep Red", "only": ["color"]})
    show.items.append(old)
    seconds = GRID.seconds_at(20)
    frame = render(show, ed.live.rig, seconds)
    save_show(show, tmp_path / "shows" / f"{track_slug(PATH)}.json")
    ed.live.track_shows.clear()
    again = ed.show(PATH)
    assert {"name": "Rec 4", "group": "par_colors"} in again.track["lanes"]
    assert render(again, ed.live.rig, seconds) == frame


# ---- recording while VirtualDJ plays: pause, loops and jumps, another track
@pytest.fixture
def vdj(ed):
    """A server over the editor, VirtualDJ's position fed by hand: feed(seconds, path) is one MIDI report."""
    import threading
    from lightshow.live import make_live_server
    from lightshow.vdj_follow import Follower, connect
    live = ed.live
    follower = Follower(live.show.track["path"])
    _, on_sysex = connect(live, follower)
    follower.feed.sysex = lambda data, t: None
    follower.path = PATH
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def feed(bar, path=PATH, playing=True):
        def follow(now, predicted, was_playing=False):   # like the real one: the deck's track is taken here
            follower.path = path
            return GRID.seconds_at(bar), playing
        follower.follow = follow
        on_sysex(b"", live.clock())

    def post(path, body):
        import urllib.request
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    def code(fn):
        import urllib.error
        try:
            fn()
        except urllib.error.HTTPError as error:
            return error.code
        return 200

    try:
        yield live, feed, post, code
    finally:
        live.stop()
        server.shutdown()


def recorded(live):
    return [(round(i.start_bar, 2), round(i.end_bar, 2)) for i in live.editor().show(PATH).items if i.layer == "reczne"]


def test_undo_during_a_pass_keeps_the_earlier_block_open(ed):
    """Q, W by mistake, Ctrl+Z: Q is open again and ends where the pass ends, not at the end of the track."""
    rec(ed, "q", 17)
    rec(ed, "w", 19)
    ed.undo(PATH)
    assert [(i.start_bar, i.effect) for i in manual(ed)] == [(17, "move")]
    ed.stop(PATH, 21)
    assert [(i.start_bar, i.end_bar) for i in manual(ed)] == [(17, 21)]


def test_move_refuses_what_is_not_a_number(ed):
    n = _block(ed, "q", 69, 80)
    for bad in ((float("nan"), 75.0), (70.0, float("inf"))):
        with pytest.raises(EditorError):
            ed.move_item(PATH, n, *bad)


def test_stop_without_a_pass_saves_nothing(ed):
    ed.show(PATH)
    ed.stop(PATH, 20)
    assert not list((ed.live.shows_dir).glob("*.json")) if ed.live.shows_dir.exists() else True


def test_vdj_silent_keys_do_not_record_a_heap_of_blocks(vdj):
    """MIDI from VirtualDJ stops while the music plays: keys are refused, the open block ends where the music
    was last heard."""
    live, feed, post, code = vdj
    feed(17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    for k in range(1, 11):
        feed(17 + k * 0.1)                             # played on to bar 18, report by report
    live.transport.anchor_t -= 2.0                     # then two seconds without a report
    assert code(lambda: post("/editor/rec", {"path": PATH, "key": "w", "lane": "Rec 1", "quantize": 1})) == 409
    assert recorded(live) == [(17.0, 18.0)]


def test_vdj_paused_keys_do_not_record(vdj):
    live, feed, post, code = vdj
    feed(17, playing=False)
    assert code(lambda: post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1"})) == 409
    assert code(lambda: post("/editor/rec", {"path": PATH, "key": "z", "lane": "Rec 3", "down": False})) == 200
    assert recorded(live) == []


def test_vdj_jump_back_ends_the_open_block_where_the_music_was(vdj):
    live, feed, post, code = vdj
    feed(17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    live.transport.set(GRID.seconds_at(21), True, live.clock())   # played on to bar 21 ...
    feed(13)                                   # ... and a loop or a jump goes back to 13
    assert recorded(live) == [(17.0, 21.0)]
    assert not live.editor().open


def test_vdj_another_track_ends_the_open_block_and_stop_still_works(vdj):
    live, feed, post, code = vdj
    feed(17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    live.transport.set(GRID.seconds_at(25), True, live.clock())   # played on to bar 25
    feed(3, path=r"H:\Other.mp3")              # the next track comes in
    assert recorded(live) == [(17.0, 25.0)]
    assert code(lambda: post("/editor/stop", {"path": PATH})) == 200


def test_moving_a_block_stays_inside_the_track(ed):
    rec(ed, "q", 17)
    ed.stop(PATH, 21)
    n = next(k for k, i in enumerate(ed.show(PATH).items) if i.layer == "reczne")
    end = max(s["end_bar"] for s in ed.show(PATH).track["sections"])
    for start, stop in ((-3, 2), (0.5, 4), (end - 1, end + 3), (500, 900)):
        with pytest.raises(EditorError):
            ed.move_item(PATH, n, start, stop)
    ed.move_item(PATH, n, 1, 5)
    ed.move_item(PATH, n, end - 4, end)
    assert (ed.show(PATH).items[n].start_bar, ed.show(PATH).items[n].end_bar) == (end - 4, end)


# ---- the same with the real Follower: decks fed by hand, its own jump confirmation
@pytest.fixture
def decks(ed):
    """deck(n, bar, path, playing, audible) sets a deck as VirtualDJ reports it and runs one real MIDI report."""
    import threading
    from lightshow.live import make_live_server
    from lightshow.vdj_follow import Follower, connect
    live = ed.live
    follower = Follower(live.show.track["path"])
    _, on_sysex = connect(live, follower)
    follower.feed.sysex = lambda data, t: None
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    clock = {"t": 1000.0}
    live.clock = lambda: clock["t"]

    def deck(n, bar, path=PATH, playing=True, audible=True, after=0.1):
        clock["t"] += after
        d = follower.feed.decks[n]
        d.time_ms, d.path, d.playing, d.audible = int(GRID.seconds_at(bar) * 1000), path, playing, audible
        on_sysex(b"", clock["t"])
        on_sysex(b"", clock["t"])              # a second report: confirms a jump like the real feed does

    def play(n, a, b, path=PATH):
        """Deck n plays from bar a to bar b, reporting every half second like VirtualDJ."""
        sec = GRID.seconds_at(a)
        while sec < GRID.seconds_at(b) - 1e-9:
            sec = min(sec + 0.5, GRID.seconds_at(b))
            deck(n, GRID.bar_at(sec), path, after=0.5)

    def post(path, body):
        import urllib.request
        req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req).read())

    def code(fn):
        import urllib.error
        try:
            fn()
        except urllib.error.HTTPError as error:
            return error.code
        return 200

    deck.play = play
    try:
        yield live, deck, post, code
    finally:
        live.stop()
        server.shutdown()


def test_real_follower_mix_to_the_other_deck_ends_the_block(decks):
    live, deck, post, code = decks
    deck(1, 17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    deck.play(1, 17, 25)                                                # played on to bar 25
    deck(2, 1, path=r"H:\Other.mp3")                                    # the next track comes in on deck 2 ...
    deck(1, 25.1, audible=False, after=0)                               # ... and deck 1 is faded out
    assert [(s, round(e)) for s, e in recorded(live)] == [(17.0, 25)]
    assert not live.editor().open
    assert code(lambda: post("/editor/stop", {"path": PATH})) == 200


def test_real_follower_new_track_on_the_playing_deck_ends_the_block(decks):
    live, deck, post, code = decks
    deck(1, 17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    deck.play(1, 17, 21)
    deck(1, 1, path=r"H:\Other.mp3")
    assert [(s, round(e)) for s, e in recorded(live)] == [(17.0, 21)]


def test_real_follower_loop_with_a_long_path(ed, decks):
    live, deck, post, code = decks
    long_path = "H:\\" + "Very Long Folder Name\\" * 6 + "Artist - Title (Extended Mix).mp3"
    live.tracks[long_path.lower()] = Track(GRID, GRID.seconds_at(107), [])
    received = long_path[:120]                                          # VirtualDJ sends 120 characters at most
    deck(1, 17, path=received)
    post("/editor/rec", {"path": long_path, "key": "q", "lane": "Rec 1", "quantize": 1})
    deck.play(1, 17, 21, path=received)
    deck(1, 17, path=received)                                          # a loop goes back
    items = [(round(i.start_bar, 2), round(i.end_bar)) for i in live.editor().show(long_path).items if i.layer == "reczne"]
    assert items == [(17.0, 21)]


def test_real_follower_polish_letters_in_the_path(ed, decks):
    live, deck, post, code = decks
    polish = r"H:\Piëtro & Łukasz - Żółta Ćma.mp3"
    live.tracks[polish.lower()] = Track(GRID, GRID.seconds_at(107), [])
    for sent in ("H:\\Pi\ufffdtro & \ufffdukasz - \ufffd\ufffd\ufffdta \ufffdma.mp3",   # 7-bit MIDI: replaced
                 "H:\\Pitro & ukasz - ta ma.mp3",                                     # or dropped
                 "H:\\Pietro & Lukasz - Zolta Cma.mp3"):                              # or without the marks
        deck(1, 17, path=sent)
        assert code(lambda: post("/editor/rec", {"path": polish, "key": "q", "lane": "Rec 1"})) == 200, sent
        post("/editor/stop", {"path": polish})


def test_vdj_key_before_bar_one_does_not_record(decks):
    live, deck, post, code = decks
    deck(1, 0.6)
    assert code(lambda: post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1"})) == 409
    assert recorded(live) == []


# ---- "Solo mój": in a solo block the automation leaves its lamps alone; the block gives their brightness
HEADS4 = ["head_1", "head_2", "head_3", "head_4"]


def _block(ed, key, a, b, **set_kw):
    rec(ed, key, a); ed.stop(PATH, b)
    n = max(k for k, i in enumerate(ed.show(PATH).items) if i.layer == "reczne")
    if set_kw:
        ed.set_item(PATH, n, **set_kw)
    return n


def test_solo_head_block_shuts_the_automation_out_of_the_heads(ed):
    show, sec = ed.show(PATH), GRID.seconds_at(70)
    auto = render(show, ed.live.rig, sec)
    n = _block(ed, "q", 69, 80)
    mixed = render(show, ed.live.rig, sec)
    assert mixed["head_1"].color == auto["head_1"].color                 # not solo: colour and light from the automation
    ed.set_item(PATH, n, solo=True)
    solo = render(show, ed.live.rig, sec)
    for k in HEADS4:
        assert solo[k].color == (1.0, 1.0, 1.0)                          # no colour lane: white, not the automation's
        assert solo[k].intensity == pytest.approx(0.9)                   # the block's own light
        assert solo[k].strobe_hz == 0
        assert solo[k].target == mixed[k].target                         # your movement
    for k in PARS:
        assert solo[k].color == auto[k].color                            # other lamps: the automation as before


def test_solo_block_brightness_and_colour_lane(ed):
    show, sec = ed.show(PATH), GRID.seconds_at(70)
    _block(ed, "q", 69, 80, solo=True, gain=0.5)
    _block(ed, "a", 69, 80)                                              # Ice Blue on the heads' colour lane
    frame = render(show, ed.live.rig, sec)
    assert frame["head_1"].intensity == pytest.approx(0.45)
    assert frame["head_1"].color != (1.0, 1.0, 1.0)


def test_manual_mode_lights_your_blocks(ed):
    show, sec = ed.show(PATH), GRID.seconds_at(70)
    _block(ed, "q", 69, 80)
    _block(ed, "1", 69, 80)
    ed.set_lanes(PATH, {}, auto_mute=True)
    frame = render(show, ed.live.rig, sec)
    assert frame["head_1"].intensity == pytest.approx(0.9)
    assert all(frame[k].intensity > 0 for k in PARS)


def test_set_item_rules_and_undo(ed):
    n = _block(ed, "q", 69, 80)
    ed.set_item(PATH, n, solo=True, gain=0.7)
    item = ed.show(PATH).items[n]
    assert item.params["solo"] is True and item.params["gain"] == 0.7
    assert ed.state(PATH)["items"][n]["solo"] is True and ed.state(PATH)["items"][n]["gain"] == 0.7
    for bad in ({"gain": 1.5}, {"gain": -0.1}, {"gain": "x"}):
        with pytest.raises(EditorError):
            ed.set_item(PATH, n, **bad)
    ed.undo(PATH)
    assert ed.show(PATH).items[n].params.get("gain") is None
    acc = _block(ed, "z", 70, 71)
    with pytest.raises(EditorError):
        ed.set_item(PATH, acc, solo=True)                                # accents already own their lamps
    auto = next(k for k, i in enumerate(ed.show(PATH).items) if i.layer == "auto")
    with pytest.raises(EditorError):
        ed.set_item(PATH, auto, solo=True)
    ed.set_item(PATH, n, solo=True)
    saved = load_show(ed.live.shows_dir / f"{track_slug(PATH)}.json")
    assert any(i.params.get("solo") for i in saved.items)


def test_state_tells_which_lamps_each_block_works_on(ed):
    """The timeline hatches only what the lights really hide: it needs each block's lamps."""
    cob, pars, black = _block(ed, "z", 41, 43), _block(ed, "x", 42, 44), _block(ed, "v", 51, 55)
    items = ed.state(PATH)["items"]
    assert items[cob]["lamps"] == ["cob_1", "cob_2"]
    assert items[pars]["lamps"] == sorted(PARS)
    assert items[black]["lamps"] == "*"
    assert all(isinstance(i["lamps"], (list, str)) for i in items)


def test_set_item_refuses_what_is_not_a_switch_or_nothing(ed):
    n = _block(ed, "q", 69, 80)
    steps = len(ed.history.get(PATH, []))
    for bad in ({"solo": "false"}, {"solo": 1}, {}):
        with pytest.raises(EditorError):
            ed.set_item(PATH, n, **bad)
    assert len(ed.history.get(PATH, [])) == steps and "solo" not in ed.show(PATH).items[n].params


def test_a_block_is_at_least_a_sixty_fourth_of_a_bar(ed):
    n = _block(ed, "q", 69, 80)
    with pytest.raises(EditorError):
        ed.move_item(PATH, n, 70.0, 70.01)
    ed.move_item(PATH, n, 70.0, 70.015625)


def test_http_item_set(vdj):
    live, feed, post, code = vdj
    feed(17)
    post("/editor/rec", {"path": PATH, "key": "q", "lane": "Rec 1", "quantize": 1})
    post("/editor/stop", {"path": PATH})
    n = next(k for k, i in enumerate(live.editor().show(PATH).items) if i.layer == "reczne")
    post("/editor/item/set", {"path": PATH, "id": n, "solo": True, "gain": 0.6})
    assert live.editor().show(PATH).items[n].params["gain"] == 0.6
    assert code(lambda: post("/editor/item/set", {"path": PATH, "id": n, "gain": 3})) == 400


# ---- "Czułość"
def _heard(monkeypatch):
    from lightshow import beats
    events = beats.Beats({"kick": [[1 + k / 4, 1.0] for k in range(400)], "clap": [], "hat": [], "stop": []})
    monkeypatch.setattr(beats, "load", lambda *a, **k: events)
    return events


def test_the_sense_slider_is_one_step_and_survives_a_new_style(ed, monkeypatch):
    ed.show(PATH)
    with pytest.raises(EditorError, match="słucham"):
        ed.set_sense(PATH, 0.5)
    assert not ed.history.get(PATH)
    events = _heard(monkeypatch)
    state = ed.state(PATH)
    assert state["heard"] and state["sense"] == 0 and state["hits"] == []
    for value in (0.1, 0.3, 0.6):                                  # dragged: the lights follow, nothing is saved
        ed.set_sense(PATH, value, hold=True)
        assert ed.show(PATH).track["sense"] == value
    saved = ed.live.shows_dir / f"{track_slug(PATH)}.json"
    assert not saved.is_file() and not ed.history.get(PATH)
    ed.set_sense(PATH, 0.7)
    assert json.loads(saved.read_text(encoding="utf-8"))["track"]["sense"] == 0.7 and len(ed.history[PATH]) == 1
    assert ed.state(PATH)["hits"]
    ed.set_style(PATH, "techno")
    assert ed.show(PATH).track["sense"] == 0.7 and ed.show(PATH).track["beats"] is events
    ed.undo(PATH); ed.undo(PATH)
    assert "sense" not in ed.show(PATH).track and "beats" not in ed.show(PATH).track
    ed.redo(PATH)
    assert ed.show(PATH).track["sense"] == 0.7
    for bad in (-0.1, 1.1, True, "1", None):
        with pytest.raises(EditorError):
            ed.set_sense(PATH, bad)


def test_a_show_nobody_touched_listens_and_a_saved_one_stays_as_it_was(ed, monkeypatch):
    from lightshow.beats import DEFAULT
    monkeypatch.setattr(ed.live, "read_audio", lambda path: None)
    assert "sense" not in ed.live._track_show(PATH).track          # nothing heard yet
    ed.set_lanes(PATH, {}, None)                                   # saved now, without it
    _heard(monkeypatch)
    ed.live.forget_track(PATH)
    assert "sense" not in ed.live._track_show(PATH).track
    (ed.live.shows_dir / f"{track_slug(PATH)}.json").unlink()
    ed.live.forget_track(PATH)
    assert ed.live._track_show(PATH).track["sense"] == DEFAULT
