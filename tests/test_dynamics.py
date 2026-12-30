from lightshow.analysis import Section
from lightshow.dynamics import plan
from lightshow.effects import HEADS, PARS
from lightshow.engine import render
from lightshow.generate import generate
from lightshow.show import Item, validate
from test_editor import GRID, PATH, ed, manual, rec


def test_staged_arrangement_leaves_room_for_heads_and_approved_lasers(ed):
    rig = ed.live.rig
    sections = [Section("intro", 1, 9), Section("break", 9, 17), Section("build", 17, 25),
                Section("drop", 25, 41), Section("outro", 41, 49)]
    show = plan(generate(PATH, sections, GRID, rig, ed.live.autoloops.bank, "bigroom"), rig)
    assert validate(show, rig) == []
    assert any(i.effect == "laser" and i.params.get("laser_only") and i.end_bar - i.start_bar == 0.25
               for i in show.items)

    def frame(bar):
        return render(show, rig, GRID.seconds_at(bar))

    assert all(frame(2)[key].intensity == 0 for key in (*HEADS, *PARS))
    assert max(frame(8)[key].intensity for key in HEADS) > 0
    assert max(frame(11)[key].intensity for key in HEADS) > 0
    assert all(frame(11)[key].intensity == frame(11)[key].uv == 0 for key in PARS)
    assert max(frame(23)[key].intensity for key in HEADS) > 0
    assert all(frame(24.75)[key].intensity == 0 for key in (*HEADS, *PARS))
    show.items.append(Item("reczne", "hit", 24.7, 24.9, {"fixtures": ["head_1"]}))
    assert frame(24.75)["head_1"].intensity == 1


def test_quick_head_hits_preserve_separate_timestamps_and_lamps(ed):
    for key, bar in zip("op09", (10.03, 10.075, 10.12, 10.165)):
        rec(ed, key, bar)
        rec(ed, key, bar + 0.008, False)
    hits = manual(ed)
    assert len(hits) == 4 and len({i.start_bar for i in hits}) == 4
    assert [i.params["fixtures"] for i in hits] == [[h] for h in HEADS]
    assert all(0.044 <= (i.end_bar - i.start_bar) * GRID.seconds_per_bar <= 0.046 for i in hits)
    assert [ed.state(PATH)["items"][-4 + n]["one_head"] for n in range(4)] == list(HEADS)


def test_head_pads_can_overlap_in_one_recorded_lane(ed):
    rec(ed, "o", 12.02, mode="replace")
    rec(ed, "p", 12.04, mode="replace")
    rec(ed, "p", 12.13, False, mode="replace")
    rec(ed, "o", 12.17, False, mode="replace")
    assert [(i.start_bar, i.end_bar) for i in manual(ed)] == [(12.02, 12.17), (12.04, 12.13)]


def test_short_head_preview_is_visible_even_if_released_before_first_output(ed):
    live = ed.live
    live.set_desk(PATH, GRID.seconds_at(12), True, 10.0, touch=True)
    live.audition_key(PATH, "o", True, 10.001)
    live.audition_key(PATH, "o", False, 10.008)
    dimmer = live.rig.address("head_1", "dimmer") - 1
    assert live.frames(10.025)[0][dimmer] == 255
    assert "o" in live.audition
    live.frames(10.075)
    assert "o" not in live.audition


def test_staged_laser_follows_moved_drop_without_moving_an_authored_cue(ed):
    sections = [Section("intro", 1, 13), Section("build", 13, 25), Section("drop", 25, 41),
                Section("groove", 41, 97), Section("outro", 97, 107)]
    ed.set_sections(PATH, sections)
    ed.set_style(PATH, "bigroom")
    rec(ed, "b", 26)
    rec(ed, "b", 26.1, False)
    request = {"start": 29, "old_start": 25, "length": 12, "before": 0.75, "after": 2, "bar": 29.01}
    preview = ed.director_drop(PATH, request)
    ed.director_drop(PATH, request | {"action": "apply", "token": preview["token"]})
    show = ed.show(PATH)
    assert [i.start_bar for i in show.items if i.effect == "laser" and i.layer == "auto"] == [31.75]
    assert [i.start_bar for i in manual(ed) if i.effect == "laser"] == [26]
