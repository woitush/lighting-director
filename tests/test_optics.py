import copy

import pytest

from lightshow.editor import EditorError
from lightshow.effects import Ctx, EFFECTS, FixtureState
from lightshow.engine import render, to_dmx
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.optics import SIM_GOBOS
from lightshow.show import Item, Show
from test_editor import PATH, ed, rec


def test_laser_only_keeps_the_stage_dark_between_laser_pulses(rig, locked):
    song = Show({}, Grid(120, 0), [
        Item("auto", "hit", 1, 5, {"fixtures": ["par_rgb_a"]}),
        Item("reczne", "uv", 1, 5, {}),
        Item("reczne", "laser", 2, 3, {"laser": "laser_green", "laser_only": True, "dark_lead": 1, "blink": 1}),
    ])
    before, prelude, during, gap, after = [render(song, rig, t) for t in (0.5, 1.4, 2.2, 3.2, 4)]
    assert before["par_rgb_a"].intensity == after["par_rgb_a"].intensity == 1
    assert during["laser_green"].intensity == 1 and not during["laser_green"].dark_beat
    assert gap["laser_green"].dark_beat
    assert prelude["laser_green"].intensity == prelude["par_rgb_a"].intensity == 0
    for frame in (during, gap):
        assert all((s.intensity, s.strobe_hz, s.uv) == (0, 0, 0)
                   for k, s in frame.items() if k != "laser_green")
        real = to_dmx(frame, rig, locked)
        assert not any(real[a - 1] for a in rig.fixtures["laser_green"].addresses)
    assert render(song, rig, 2.2, mix={"allow_laser_only": False})["par_rgb_a"].intensity == 1


def test_live_laser_only_clears_ambient_light_and_operator_flash(rig, cal):
    show = Show({"path": "test.wav", "length_s": 12}, Grid(120, 0), [
        Item("reczne", "laser", 1, 3, {"laser": "laser_green", "laser_only": True}),
    ])
    live = Live(show, rig, cal)
    live.home.now.update(dict.fromkeys(live.home.now, (1.0, 1.0, 1.0)))
    base = render(show, rig, 0.4)
    base["par_rgb_a"].intensity = 1.0
    sim, _ = live._finish(base, 1.2, 0.4, 0.4)
    assert sim[rig.address("par_rgb_a", "intensity") - 1] == 0
    assert all(not any(rgb) for rgb in live.home.now.values())


def test_gobo_uses_only_the_named_calibration(rig, cal):
    states = {key: FixtureState() for key in rig.fixtures}
    look = {"heads": ["head_1"], "target": "centre"}
    EFFECTS["spot"](Ctx(rig, states, look, 1, None))
    states["head_1"].gobo = "rings"
    address = rig.address("head_1", "gobo") - 1
    assert to_dmx(states, rig, cal)[address] == 0
    mapped = copy.deepcopy(cal)
    mapped["head"]["gobos"] = dict(SIM_GOBOS)
    assert to_dmx(states, rig, mapped)[address] == SIM_GOBOS["rings"]


def test_edits_persist_and_reject_a_preset_from_the_other_laser(ed):
    ed.live.cal = copy.deepcopy(ed.live.cal)
    entries = ed.live.cal["lasers"]["approved"]
    green = next(e for e in entries if e["laser"] == "laser_green")
    rgb = next(e for e in entries if e["laser"] == "laser_rgb")
    green["name"], rgb["name"] = "Próba zielonego", "Próba RGB"
    rec(ed, "b", 9)
    rec(ed, "b", 9.5, False)
    cue = next(i["id"] for i in ed.state(PATH)["items"] if i["layer"] == "reczne" and i["effect"] == "laser")
    ed.tune(PATH, cue, {"look": green["name"], "laser_only": True})
    item = ed.state(PATH)["items"][cue]
    assert item["look"] == green["name"] and item["laser_only"]
    with pytest.raises(EditorError):
        ed.tune(PATH, cue, {"look": rgb["name"]})
    ed.tune(PATH, cue, {"laser": "laser_rgb", "look": rgb["name"], "laser_only": False})
    item = ed.state(PATH)["items"][cue]
    assert item["laser"] == "laser_rgb" and item["look"] == rgb["name"] and not item["laser_only"]


def test_strobe_follows_irregular_detected_onsets_and_stays_dark_between_them(rig, cal):
    song = Show({"path": "test.wav", "length_s": 12,
                 "beats": {"kick": [[1.17, 0.9], [1.73, 1.0]], "clap": [[1.181, 0.85]],
                           "hat": [[1.40, 1.0]], "stop": []}},
                Grid(120, 0), [Item("reczne", "strobe", 1, 3, {"fixtures": ["cob_1"], "timing": "music"})])
    samples = [1, 1.2, 1.221, 1.5, 1.743]
    assert [render(song, rig, song.grid.seconds_at(bar))["cob_1"].intensity for bar in samples] == [0, 1, 0, 0, 1]
    live = Live(song, rig, cal)
    live.op.press("strobe", 0.0, latch=True)
    for now, bar, level in zip((0, 0.1, 0.2, 0.3, 0.4), samples, [0, 255, 0, 0, 255]):
        live.transport.set(song.grid.seconds_at(bar), True, now)
        assert live.frames(now)[1][rig.address("cob_1", "intensity") - 1] == level
    live.transport.set(song.grid.seconds_at(1.743), False, 0.5)
    assert live.frames(0.5)[1][rig.address("cob_1", "intensity") - 1] == 0
