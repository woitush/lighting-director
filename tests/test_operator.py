import pytest

from lightshow.effects import FixtureState, color
from lightshow.operator import Operator, apply_operator
from lightshow.palettes import PALETTES

BAR = 240 / 140  # seconds per bar at 140 BPM


def lit_frame(rig):
    return {key: FixtureState(intensity=0.5 if rig.fixtures[key].kind not in ("fog", "laser") else 0.0,
                              color=(1.0, 0.0, 0.0)) for key in rig.fixtures}


def held(op, name, start, until, step=0.2):
    op.press(name, start)
    t = start
    while t < until:
        t += step
        op.keepalive(name, t)
    return t


def test_hold_released_when_panel_goes_quiet():
    op = Operator(BAR)
    op.press("fog", 0.0)
    assert "fog" in op.active(0.5)
    assert "fog" not in op.active(0.7)


def test_fog_max_ten_seconds_then_thirty_seconds_pause():
    op = Operator(BAR)
    held(op, "fog", 0.0, 9.5)
    assert "fog" in op.active(9.9)
    t = held(op, "fog", 9.9, 15.0)
    assert "fog" not in op.active(t)
    assert op.press("fog", 39.0) is not None
    assert op.press("fog", 40.1) is None


def test_short_fog_puff_gets_short_pause():
    op = Operator(BAR)
    held(op, "fog", 0.0, 1.9)
    op.release("fog", 2.0)
    assert op.press("fog", 7.9) is not None             # pause = 3 × 2 s
    assert op.press("fog", 8.1) is None


def test_release_ends_hold_and_starts_cooldown():
    op = Operator(BAR)
    op.press("fog", 0.0)
    op.release("fog", 0.5)
    assert "fog" not in op.active(0.6)
    assert op.press("fog", 1.0) is not None


def test_palette_changes_colour_but_keeps_show_levels(rig):
    op = Operator(BAR)
    op.set(palette="Ice Blue")
    frame = apply_operator(lit_frame(rig), op, rig, 0.0)
    assert frame["par_rgbwauv_1"].intensity == 0.5
    assert frame["par_rgbwauv_1"].color == pytest.approx(color(PALETTES["Ice Blue"]["par_colors"][0]))
    assert frame["head_1"].color == pytest.approx(color(PALETTES["Ice Blue"]["head_colors"][0]))


def test_dark_lamps_stay_dark_under_palette(rig):
    op = Operator(BAR)
    op.set(palette="Deep Red")
    frame = lit_frame(rig)
    frame["par_rgb_a"].intensity = 0.0
    assert apply_operator(frame, op, rig, 0.0)["par_rgb_a"].intensity == 0.0


def test_blackout_darkens_lights_but_not_fog(rig):
    op = Operator(BAR)
    op.press("fog", 0.0)
    op.press("blackout", 0.0)
    frame = apply_operator(lit_frame(rig), op, rig, 0.1)
    assert all(frame[k].intensity == 0 for k in rig.fixtures if rig.fixtures[k].kind not in ("fog",))
    assert frame["fog"].intensity == 1.0


def test_master_scales_lights(rig):
    op = Operator(BAR)
    op.set(master=0.5)
    assert apply_operator(lit_frame(rig), op, rig, 0.0)["cob_1"].intensity == pytest.approx(0.25)


def test_uv_and_heads_target(rig):
    op = Operator(BAR)
    op.set(uv=True, heads="console")
    frame = apply_operator(lit_frame(rig), op, rig, 0.0)
    assert frame["par_rgbwauv_2"].uv == 1.0
    assert frame["head_3"].target == (*rig.console(), 1.0)
    assert frame["head_3"].intensity >= 0.7


def test_strobe_blinks_pars_and_cobs(rig):
    op = Operator(BAR)
    op.press("strobe", 0.0)
    values = {apply_operator(lit_frame(rig), op, rig, i / 80)["cob_2"].intensity for i in range(40)}
    assert values == {0.0, 1.0}


def test_program_resets_toggles(rig):
    op = Operator(BAR)
    op.set(palette="Deep Red", uv=True, heads="up", master=0.3)
    op.reset()
    assert op.palette is None and not op.uv and op.heads is None and op.master == 1.0


def test_unknown_control_rejected():
    op = Operator(BAR)
    with pytest.raises(ValueError):
        op.press("laser", 0.0)
    with pytest.raises(ValueError):
        op.set(palette="Nope")
