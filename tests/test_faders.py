"""Brightness sliders recorded by hand: the movement becomes "Jasność" blocks of that group of lamps."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from lightshow.editor import EditorError
from lightshow.engine import render
from test_blocks import PATH, ed, record  # noqa: F401  (ed is a fixture)


def fades(ed):
    return sorted((i["start"], i["end"], i["from"], i["to"], "+".join(i["groups"])) for i in ed.state(PATH)["items"] if i["effect"] == "fade")


def move(a, b, *parts):
    return {"from": a, "to": b, "parts": [dict(zip(("start", "end", "from", "to"), p)) for p in parts]}


def test_a_movement_becomes_blocks_of_that_group_in_one_step(ed):
    done = ed.record_fades(PATH, {"heads": move(33, 41, (33, 37, 1, 0.3), (37, 41, 0.3, 0.3)), "cob": move(35, 41, (35, 41, 0, 0))}, take="t")
    assert done == 3
    assert fades(ed) == [(33, 37, 1, 0.3, "heads"), (35, 41, 0, 0, "cob"), (37, 41, 0.3, 0.3, "heads")]
    assert all(i["lane"] == "Jasność" for i in ed.state(PATH)["items"] if i["effect"] == "fade")
    ed.undo(PATH)
    assert fades(ed) == []


def test_what_you_record_replaces_what_that_slider_did_there_before(ed):
    ed.record_fades(PATH, {"heads": move(33, 49, (33, 49, 1, 0))})
    ed.record_fades(PATH, {"heads": move(37, 41, (39, 41, 0.5, 0.5))})                 # at 37-39 the slider stood at full
    assert fades(ed) == [(33, 37, 1, 0.75, "heads"), (39, 41, 0.5, 0.5, "heads"), (41, 49, 0.5, 0, "heads")]


def test_the_other_lamps_of_a_drawn_block_keep_their_brightness(ed):
    ed.add_fade(PATH, 33, 49, 1.0, 0.0)
    ed.record_fades(PATH, {"pars": move(37, 41, (37, 41, 1, 0.2))})
    assert fades(ed) == [(33, 37, 1, 0.75, "heads+pars+cob+home"), (37, 41, 0.75, 0.5, "heads+cob+home"), (37, 41, 1, 0.2, "pars"),
                         (41, 49, 0.5, 0, "heads+pars+cob+home")]


def test_a_slider_left_at_full_only_clears(ed):
    ed.record_fades(PATH, {"cob": move(33, 41, (33, 41, 0, 0))})
    assert ed.record_fades(PATH, {"cob": move(33, 41)}) == 0 and fades(ed) == []


def test_it_plays_what_was_moved(ed):
    ed.record_fades(PATH, {"pars": move(33, 41, (33, 37, 1, 0), (37, 41, 0, 1))})
    show = ed.show(PATH)
    light = lambda bar: sum(render(show, ed.live.rig, show.grid.seconds_at(bar))[k].intensity for k in ("par_rgb_a", "par_rgb_b", "par_rgb_c", "par_rgb_d"))
    assert light(36.99) < 0.05


def test_the_end_of_the_track_cuts_it_and_nonsense_is_refused(ed):
    end = ed.state(PATH)["sections"][-1]["end_bar"]
    ed.record_fades(PATH, {"heads": move(end - 4, end + 1, (end - 4, end + 1, 1, 0))})
    assert fades(ed) == [(end - 4, end, 1, pytest.approx(0.2), "heads")]
    before, steps = fades(ed), len(ed.history[PATH])
    for wrong in ({}, None, {"lasers": move(1, 2)}, {"heads": move(5, 4)}, {"heads": move(1, 9, (1, 5, 1, 2))}, {"heads": move(1, 9, (3, 2, 1, 0))},
                  {"heads": move(1, 9, (1, 5, 1, 0), (4, 6, 1, 0))}, {"heads": move(1, 9, (8, 12, 1, 0))}, {"heads": {"from": 1}},
                  {"heads": move(1, float("nan"))}, {"heads": move(1, 9, *[(1, 2, 1, 0)] * 2000)}):
        with pytest.raises(EditorError):
            ed.record_fades(PATH, wrong)
    assert fades(ed) == before and len(ed.history[PATH]) == steps


def test_a_slider_shows_on_the_stage_without_recording(ed):
    live, now = ed.live, [100.0]
    live._editor, live.clock = ed, lambda: now[0]
    ed.record_fades(PATH, {"pars": move(33, 49, (33, 49, 0, 0))})                      # recorded dark
    seconds = ed.show(PATH).grid.seconds_at(40)
    live.set_desk(PATH, seconds, False, now[0], touch=True)
    pars = lambda: live._desk_base(now[0])[0]["par_rgb_a"].intensity + live._desk_base(now[0])[0]["par_rgb_b"].intensity
    assert pars() == 0
    live.audition_fade(PATH, "pars", 1.0, now[0]); assert pars() > 0                  # the hand wins over the recording
    live.audition_fade(PATH, "pars", 0.0, now[0]); assert pars() == 0
    live.audition_fade(PATH, "pars", 1.0, now[0]); live.audition_fade(PATH, "pars", None, now[0]); assert pars() == 0
    for group, level in (("lasers", 0.5), ("pars", 2), ("pars", "x"), ("pars", True)):
        with pytest.raises(ValueError):
            live.audition_fade(PATH, group, level, now[0])
    with pytest.raises(LookupError):
        live.audition_fade(r"H:\Merkury - Other.mp3", "pars", 0.5, now[0])
    assert len(fades(ed)) == 1


def test_over_http(ed):
    from lightshow.live import make_live_server
    ed.live._editor = ed
    server = make_live_server(ed.live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(url, body):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}{url}", json.dumps({"path": PATH} | body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())
    try:
        assert post("/editor/fade/record", {"moves": {"heads": move(33, 41, (33, 41, 1, 0))}, "take": "t"}) == (200, {"ok": True, "count": 1})
        assert post("/editor/fade/record", {"moves": {"heads": 3}})[0] == 400
        assert post("/editor/audition", {"fade": "heads", "level": 0.5})[0] == 409     # Edycja plays nothing
        # Three sliders moved all the time through a long track: one request, far over what a button sends.
        wave = move(1, 41, *((1 + n / 20, 1 + (n + 1) / 20, 0.2 + n % 2 / 2, 0.7 - n % 2 / 2) for n in range(800)))
        long = {"moves": {"heads": wave, "pars": wave, "cob": wave}, "take": "long"}
        assert len(json.dumps(long)) > 100_000 and post("/editor/fade/record", long) == (200, {"ok": True, "count": 2400})
        assert len([f for f in fades(ed) if f[4] == "cob"]) == 800
        # Selecting very many blocks at once is a long list too.
        assert post("/editor/items/delete", {"ids": ["x" * 12] * 2000})[1]["error"] != "zła długość"
        status, answer = post("/editor/fade/record", {"moves": {}, "take": "x" * (3 << 20)})
        assert status == 413 and "za duż" in answer["error"]
        assert post("/panel/login", {"code": "x" * 5000})[0] == 413                     # the other doors stay narrow
    finally:
        server.shutdown(); server.server_close()


def test_a_movement_sent_again_after_a_lost_answer_is_there_once(ed):
    sent = {"heads": move(40, 44, (40, 42, 1.0, 0.4), (42, 44, 0.4, 0.4))}
    ed.record_fades(PATH, sent, "t")
    once = fades(ed)
    ed.record_fades(PATH, sent, "t")
    assert len(once) == 2 and fades(ed) == once
