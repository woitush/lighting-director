import pytest

from lightshow.effects import FixtureState
from lightshow.engine import render, to_dmx
from lightshow.grid import Grid
from lightshow.show import Item, Show, validate

RED = "#ff1111"
PALETTE_40 = {"par_colors": [RED] * 6, "head_colors": [RED] * 4, "par_level": 0.38, "head_level": 0.42}


def make_show(items):
    return Show(track={"path": "x.mp3", "length_s": 60.0}, grid=Grid(140, 0.07), items=items)


@pytest.fixture
def show():
    return make_show([
        Item("auto", "palette", 1, 9, PALETTE_40),
        Item("auto", "circle", 5, 9, {"colors": ["#ffffff"] * 4, "levels": [0.8] * 4}),
        Item("auto", "hit", 7, 7.25, {"fixtures": ["cob_1"], "level": 1.0, "color": "#ffffff"}),
    ])


def test_render_is_pure_function_of_time(show, rig):
    seconds = show.grid.seconds_at(7.1)
    a = render(show, rig, seconds)
    render(show, rig, 10.0)
    render(show, rig, 2.0)
    assert render(show, rig, seconds) == a


def test_reczne_layer_overrides_auto(rig):
    show = make_show([Item("reczne", "hit", 1, 2, {"fixtures": ["par_rgb_a"], "level": 0.9, "color": "#00ff00"}),
                      Item("auto", "hit", 1, 2, {"fixtures": ["par_rgb_a"], "level": 0.2, "color": "#ff0000"})])
    st = render(show, rig, show.grid.seconds_at(1.5))["par_rgb_a"]
    assert st.intensity == pytest.approx(0.9)
    assert st.color == pytest.approx((0.0, 1.0, 0.0))


def test_blackout_zeroes_everything(rig):
    show = make_show([Item("auto", "palette", 1, 9, PALETTE_40), Item("auto", "blackout", 4, 5, {})])
    frame = render(show, rig, show.grid.seconds_at(4.5))
    assert all(s.intensity == 0 for s in frame.values())


def test_blackout_wins_over_items_that_start_later(rig):
    show = make_show([Item("auto", "blackout", 4, 5, {}),
                      Item("auto", "hit", 4.5, 6, {"fixtures": ["par_rgb_c"], "level": 1.0})])
    assert render(show, rig, show.grid.seconds_at(4.75))["par_rgb_c"].intensity == 0
    assert render(show, rig, show.grid.seconds_at(5.5))["par_rgb_c"].intensity == 1.0


def test_items_outside_their_bars_do_nothing(rig):
    show = make_show([Item("auto", "hit", 3, 4, {"fixtures": ["par_rgb_b"], "level": 1.0})])
    assert render(show, rig, show.grid.seconds_at(2.9))["par_rgb_b"].intensity == 0
    assert render(show, rig, show.grid.seconds_at(4.0))["par_rgb_b"].intensity == 0


def test_strobe_blinks(rig):
    show = make_show([Item("auto", "strobe", 2, 2.5, {"fixtures": ["cob_2"], "level": 1.0, "hz": 8})])
    start = show.grid.seconds_at(2)
    values = [render(show, rig, start + i / 64)["cob_2"].intensity for i in range(32)]
    assert 0 in values and 1.0 in values


def test_fog_and_unapproved_laser_channels_always_zero(rig, locked):
    frame = {k: FixtureState(intensity=1.0) for k in rig.fixtures}
    dmx = to_dmx(frame, rig, locked)
    assert dmx[190:197] == bytes(7)
    assert dmx[160:168] == bytes(8)
    assert dmx[170:182] == bytes(12)


def test_par_dmx_values(rig, cal):
    dmx = to_dmx({"par_rgb_a": FixtureState(intensity=0.5, color=(1, 0, 0))}, rig, cal)
    assert len(dmx) == 512
    assert dmx[0] == 128 and dmx[1] == 255 and dmx[2] == 0


def test_head_dmx_has_dimmer_shutter_and_wheel(rig, cal):
    dmx = to_dmx({"head_2": FixtureState(intensity=1.0, color=(0.0, 0.0, 1.0), target=(2.5, 2.0, 0.0))}, rig, cal)
    start = rig.address("head_2", "pan")
    assert dmx[start - 1 + 7] == 255                       # dimmer, channel 8
    assert dmx[start - 1 + 6] == cal["head"]["shutter_open"]  # shutter, channel 7
    assert dmx[start - 1 + 4] == cal["head"]["wheel"]["blue"]  # colour wheel, channel 5


def test_strobe_limit_validation(rig):
    show = make_show([Item("auto", "strobe", 10, 12, {"fixtures": ["cob_1"]})])
    assert any("strobo" in e for e in validate(show, rig))


def test_strobe_gap_validation(rig):
    show = make_show([Item("auto", "strobe", 10, 10.5, {"fixtures": ["cob_1"]}),
                      Item("auto", "strobe", 14, 14.5, {"fixtures": ["cob_1"]})])
    assert any("strobo" in e for e in validate(show, rig))


def test_strobe_rate_validation(rig):
    show = make_show([Item("auto", "strobe", 10, 10.5, {"fixtures": ["cob_1"], "hz": 40})])
    assert any("strobo" in e for e in validate(show, rig))


def test_validate_rejects_unknown_laser(rig):
    show = make_show([Item("auto", "laser", 1, 2, {"laser": "laser_nope"})])
    assert any("laser_nope" in e for e in validate(show, rig))


def test_validate_rejects_unknown_effect_and_reversed_bars(rig):
    errors = validate(make_show([Item("auto", "nope", 1, 2, {}), Item("auto", "hit", 3, 2, {})]), rig)
    assert len(errors) == 2


def test_palette_target_limits_which_lamps_change(rig):
    from lightshow.effects import HEADS, PARS
    from lightshow.palettes import PALETTES
    pal = PALETTES["Red Blue Split"]
    at = lambda target: render(make_show([Item("auto", "palette", 1, 9, pal | ({"target": target} if target else {}))]),
                               rig, make_show([]).grid.seconds_at(2))
    both, pars, heads = at(None), at("pars"), at("heads")
    assert all(pars[k] == both[k] for k in PARS) and all(pars[k] == FixtureState() for k in HEADS)
    assert all(heads[k] == both[k] for k in HEADS) and all(heads[k] == FixtureState() for k in PARS)
    assert at("all") == both


def test_a_cob_dims_both_whites_together(rig, cal):
    dmx = to_dmx({"cob_1": FixtureState(intensity=0.5)}, rig, cal)
    assert list(dmx[140:146]) == [128, 128, 0, 0, 0, 0]


def test_a_checked_fog_machine_gives_as_much_smoke_as_asked(rig, cal):
    checked = {**cal, "fog": {"channel": 1, "on": 255, "verified": True}}
    assert to_dmx({"fog": FixtureState(intensity=0.4)}, rig, checked)[190] == 102
