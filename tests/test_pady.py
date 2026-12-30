"""The DDJ-800's pads (through VirtualDJ) and the Stream Deck (over HTTP) press the same buttons as the Występ page."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import pytest

from lightshow.effects import HEADS, PARS
from lightshow.pult import PAD_NOTE, first_pads
from test_live_hardening import live, request, server  # noqa: F401
from test_pult import lit, mix  # noqa: F401

VDJ = Path(__file__).resolve().parent.parent / "vdj"


def pad(m, number, down):
    m.short(0x90 if down else 0x80, PAD_NOTE + number - 1, 127 if down else 0, m.t)


def on(m, name):
    return m.live.op.status(m.t)["holds"][name]["on"]


# ---- pads
def test_a_pad_holds_the_blackout_as_long_as_it_is_down(mix):  # noqa: F811
    pad(mix, 1, True)
    mix.run(8)                                               # a pad says nothing while it is held
    assert lit(mix) == set()
    pad(mix, 1, False)
    assert set(PARS) <= lit(mix)


def test_a_note_on_with_no_force_is_a_release_too(mix):  # noqa: F811
    pad(mix, 1, True)
    mix.short(0x90, PAD_NOTE, 0, mix.t)
    assert not on(mix, "blackout")


def test_blackout_and_a_laser_on_two_pads(mix):  # noqa: F811
    pad(mix, 1, True)
    pad(mix, 5, True)
    assert lit(mix) == {"laser_green"}
    pad(mix, 6, True)
    pad(mix, 5, False)
    assert lit(mix) == {"laser_rgb"}


def test_what_virtualdj_repeats_or_sends_at_its_start_does_nothing(mix):  # noqa: F811
    for number in range(1, 17):
        pad(mix, number, False)
    pad(mix, 9, True)
    pad(mix, 9, True)
    assert mix.live.op.muted == {"pars"}                     # pressed once, not switched back


def test_quiet_loop_and_let_go(mix):  # noqa: F811
    for number in (2, 7):
        pad(mix, number, True)
        pad(mix, number, False)
    assert mix.live.quiet is not None and mix.live.autoloops.on
    pad(mix, 8, True)
    assert mix.live.quiet is None and not mix.live.autoloops.on


def test_a_pad_puts_out_what_was_switched_on_elsewhere(mix):  # noqa: F811
    mix.live.op.press("blackout", mix.t, latch=True)
    pad(mix, 1, True)
    pad(mix, 1, False)
    assert not on(mix, "blackout")


def test_a_refused_pad_says_why_and_the_music_goes_on(mix):  # noqa: F811
    for path in list(mix.live.track_shows):
        mix.live.track_shows[path].track.pop("sections", None)
    pad(mix, 2, True)
    mix.run(1)
    said = json.loads(mix.live.event(mix.t, None))["pads"]
    assert "drop" in said["note"] and set(PARS) <= lit(mix)


def test_a_broken_button_never_stops_the_music(mix, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mix.live, "pult", lambda *a, **k: 1 / 0)
    pad(mix, 1, True)
    mix.run(1)
    assert set(PARS) <= lit(mix)


def test_virtualdj_gone_lets_go_of_what_a_pad_held(mix):  # noqa: F811
    pad(mix, 1, True)
    mix.run(1)
    mix.t += 20
    mix.live.frames(mix.t)
    assert not on(mix, "blackout")


def test_the_page_sees_which_pad_is_down(mix):  # noqa: F811
    pad(mix, 4, True)
    assert json.loads(mix.live.event(mix.t, None))["pads"]["down"] == [4]
    pad(mix, 4, False)
    assert json.loads(mix.live.event(mix.t, None))["pads"]["down"] == []


def test_a_pad_can_do_something_else_and_it_is_remembered(mix, tmp_path):  # noqa: F811
    m = mix
    m.live.settings_path = tmp_path / "ustawienia.json"
    m.live.set_lead({"stage": 40})
    m.live.set_pad(1, "mute:heads", "hold")
    m.live.set_pad(3, "strobe", "click")
    m.live.set_pad(4, None, "hold")
    pad(m, 1, True)
    assert not lit(m) & set(HEADS)
    pad(m, 3, True)
    pad(m, 3, False)
    assert on(m, "strobe")                                   # a click switches it on
    pad(m, 4, True)
    assert not on(m, "fog")
    m.live.pads = first_pads(m.live.op.lasers)
    m.live.lead = {"stage": 0, "home": 0}
    m.live.load_settings()
    assert m.live.pads[0]["button"] == "mute:heads" and m.live.pads[2]["way"] == "click" and m.live.pads[3]["button"] is None
    assert m.live.lead["stage"] == 40


@pytest.mark.parametrize("number,button,way", [(0, "fog", "hold"), (17, "fog", "hold"), (1, "kuchnia", "hold"), (1, "fog", "czasem"), (True, "fog", "hold")])
def test_a_wrong_assignment_is_refused(mix, number, button, way):  # noqa: F811
    with pytest.raises(ValueError):
        mix.live.set_pad(number, button, way)
    assert mix.live.pads == first_pads(mix.live.op.lasers)


def test_spoilt_settings_leave_the_pads_as_they_were_made(mix, tmp_path):  # noqa: F811
    mix.live.settings_path = tmp_path / "ustawienia.json"
    mix.live.settings_path.write_text(json.dumps({"lead": {"stage": 5}, "pads": [{"button": "x"}, 3]}), encoding="utf-8")
    mix.live.load_settings()
    assert mix.live.pads == first_pads(mix.live.op.lasers) and mix.live.lead["stage"] == 5


# ---- the Stream Deck
def buttons(server):  # noqa: F811
    status, body, _ = request(server, "GET", "/pult")
    assert status == 200
    return {b["id"]: b for b in json.loads(body)["buttons"]}


def press(server, name, do):  # noqa: F811
    status, body, _ = request(server, "POST", "/pult", {"id": name, "do": do})
    return status, json.loads(body)


def test_the_list_says_what_there_is_and_what_is_on(live, server):  # noqa: F811
    first = buttons(server)
    assert {"blackout", "quiet", "let_go", "laser_green", "uv", "mute:home", "palette:Ice Blue", "heads:console"} <= set(first)
    assert all(b["label"] and b["group"] and isinstance(b["on"], bool) and isinstance(b["text"], str) for b in first.values())
    assert press(server, "blackout", "toggle") == (200, {"ok": True, "on": True})
    assert press(server, "mute:home", "on") == (200, {"ok": True, "on": True})
    assert press(server, "palette:Ice Blue", "toggle")[1]["on"] and press(server, "heads:up", "toggle")[1]["on"]
    now = buttons(server)
    assert {k for k, b in now.items() if b["on"]} >= {"blackout", "mute:home", "palette:Ice Blue", "heads:up"}
    assert press(server, "blackout", "toggle")[1]["on"] is False
    press(server, "let_go", "toggle")
    assert not any(b["on"] for b in buttons(server).values())


def test_every_button_answers_and_none_of_it_breaks(live, server):  # noqa: F811
    for name in buttons(server):
        for do in ("toggle", "off", "on", "down", "keep", "up"):
            status, body = press(server, name, do)
            assert status == 200 and (body["ok"] or body["reason"]), (name, do)
    press(server, "let_go", "toggle")


def test_a_wrong_press_is_refused(server):  # noqa: F811
    assert press(server, "kuchnia", "toggle")[0] == 400 and press(server, "blackout", "może")[0] == 400


def test_a_deck_that_stops_talking_lets_go_and_keep_alone_lights_nothing(mix):  # noqa: F811
    live = mix.live
    live.pult("blackout", "down", mix.t)
    for _ in range(8):
        mix.run(0.25)
        live.pult("blackout", "keep", mix.t)
    assert on(mix, "blackout")
    mix.run(1)
    assert not on(mix, "blackout")
    live.pult("blackout", "keep", mix.t)
    assert not on(mix, "blackout")
    live.pult("blackout", "down", mix.t)
    live.pult("blackout", "up", mix.t)
    assert not on(mix, "blackout")


# ---- the files for VirtualDJ
def test_virtualdj_sends_every_pad_as_its_own_note():
    page = ET.parse(VDJ / "Lightshow_pads.xml").getroot()
    device = ET.parse(VDJ / "Lightshow.xml").getroot()
    mapper = {m.get("value"): m.get("action") for m in ET.parse(VDJ / "Lightshow_mapper.xml").getroot()}
    notes = {e.get("name"): int(e.get("note"), 16) for e in device.iter("led") if e.get("note")}
    assert len(set(notes.values())) == len(notes)
    for number in range(1, 17):
        element = page.find(f"pad{number}" if number <= 8 else f"shift_pad{number - 8}")
        assert element.text == f"set '$ld_pad{number}' 1 while_pressed" and element.get("name")
        assert notes[f"PAD_{number}"] == PAD_NOTE + number - 1 and mapper[f"PAD_{number}"] == f"var '$ld_pad{number}'"
    assert {e.get("name") for e in device.iter() if e.get("name") and e.tag != "device"} == set(mapper)


def test_every_button_fits_a_key_of_the_deck(live, server):  # noqa: F811
    listed = json.loads(request(server, "GET", "/pult")[1])["buttons"]
    for b in listed:
        lines = b["short"].split("\n")
        assert len(lines) <= 2 and all(0 < len(line) <= 8 for line in lines), b
        assert len(b["color"]) == 7 and int(b["color"][1:], 16) >= 0 and b["state"] in ("on", "off", "pause")
    assert [b["id"] for b in listed] == list(live.buttons) and len(listed) == 30       # always in the same order
    press(server, "fog", "on"), press(server, "fog", "off")
    fog = buttons(server)["fog"]
    assert fog["state"] == "pause" or fog["text"] == ""
    press(server, "mute:cob", "on")
    assert buttons(server)["mute:cob"]["state"] == "on"
