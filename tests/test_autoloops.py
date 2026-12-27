import pytest

from conftest import angle_deg, sub
from lightshow.autoloops import par_order, render_autoloop, validate_autoloop
from lightshow.effects import HEADS, color
from lightshow.moves import move_direction
from lightshow.palettes import PALETTES

SPB = 240 / 140


def loop(**kw):
    base = {"name": "T", "palette": "Pink Teal Split", "pars": "static", "pars_level": 0.8,
            "heads": {"position": "center", "motion": "pan", "cycle": 1, "step": False, "phase": "together", "size": "medium"},
            "heads_level": 0.7, "cob": "off", "strobe": "off"}
    base.update(kw)
    return base


def at(rig, lp, bar):
    return render_autoloop(lp, rig, bar, (bar - 1) * SPB)


def levels(frame, keys):
    return [frame[k].intensity for k in keys]


def test_static_pars_take_palette_colours(rig):
    f = at(rig, loop(), 1.3)
    order = par_order(rig)
    assert all(f[k].intensity == pytest.approx(0.8) for k in order)
    from lightshow.effects import PARS
    for key, value in zip(PARS, PALETTES["Pink Teal Split"]["par_colors"]):
        assert f[key].color == color(value)


def test_pulse_is_bright_on_the_beat_and_low_between(rig):
    lp = loop(pars="pulse")
    on, mid = at(rig, lp, 2.0), at(rig, lp, 2.0 + 0.125 * 0.9)      # on the beat, ~0.9 of a beat later
    k = "par_rgb_a"
    assert on[k].intensity == pytest.approx(0.8) and mid[k].intensity < 0.4


def test_pulse13_skips_beats_2_and_4(rig):
    lp = loop(pars="pulse13")
    assert at(rig, lp, 2.0)[par_order(rig)[0]].intensity > 0.7               # beat 1
    assert at(rig, lp, 2.25)[par_order(rig)[0]].intensity < 0.3              # beat 2
    assert at(rig, lp, 2.5)[par_order(rig)[0]].intensity > 0.7               # beat 3


def test_chase_runs_left_to_right_one_beat_each(rig):
    order = par_order(rig)
    lp = loop(pars="chase")
    for beat in range(len(order)):
        f = at(rig, lp, 1.0 + beat / 4 + 0.01)
        bright = [k for k in order if f[k].intensity > 0.5]
        assert bright == [order[beat % len(order)]]


def test_pingpong_comes_back(rig):
    order = par_order(rig)
    lp = loop(pars="pingpong")
    seq = []
    for beat in range(2 * len(order) - 2):
        f = at(rig, lp, 1.0 + beat / 4 + 0.01)
        seq.append(next(k for k in order if f[k].intensity > 0.5))
    assert seq[:len(order)] == order and seq[len(order):] == order[-2:0:-1]


def test_alternate_swaps_halves_each_beat(rig):
    order = par_order(rig)
    lp = loop(pars="alternate")
    a, b = at(rig, lp, 1.01), at(rig, lp, 1.26)
    assert a[order[0]].intensity > 0.5 > a[order[1]].intensity
    assert b[order[1]].intensity > 0.5 > b[order[0]].intensity


def test_breathe_is_smooth_and_sparkle_repeatable(rig):
    lp = loop(pars="breathe")
    values = [at(rig, lp, 1 + i / 32)["par_rgb_a"].intensity for i in range(64)]
    assert max(values) - min(values) > 0.4
    assert max(abs(x - y) for x, y in zip(values, values[1:])) < 0.1
    sp = loop(pars="sparkle")
    assert levels(at(rig, sp, 3.3), par_order(rig)) == levels(at(rig, sp, 3.3), par_order(rig))
    assert levels(at(rig, sp, 3.3), par_order(rig)) != levels(at(rig, sp, 3.42), par_order(rig))


def test_second_palette_in_bars_5_to_8(rig):
    lp = loop(palette_b="Deep Red")
    assert at(rig, lp, 2.0)["par_rgb_a"].color == color(PALETTES["Pink Teal Split"]["par_colors"][2])
    assert at(rig, lp, 6.0)["par_rgb_a"].color == color("#ff1111")
    assert at(rig, lp, 10.0)["par_rgb_a"].color == color(PALETTES["Pink Teal Split"]["par_colors"][2])


def test_heads_follow_the_move_in_palette_colours(rig):
    lp = loop()
    f = at(rig, lp, 1.25)
    for i, head in enumerate(HEADS):
        expected = move_direction(rig, head, lp["heads"], beats=1.0)
        assert angle_deg(sub(f[head].target, rig.fixtures[head].pos), expected) < 0.1
        assert f[head].intensity == pytest.approx(0.7)
        assert f[head].color == color(PALETTES["Pink Teal Split"]["head_colors"][i])


def test_cob_hit_on_one_and_build_in_last_bar(rig):
    hit = loop(cob="hit1")
    assert at(rig, hit, 3.0)["cob_1"].intensity > 0.8
    assert at(rig, hit, 3.25)["cob_1"].intensity == 0
    build = loop(cob="build")
    assert at(rig, build, 4.0)["cob_1"].intensity == 0
    assert max(at(rig, build, 8.0 + i / 16)["cob_1"].intensity for i in range(16)) > 0.8


def test_strobe_only_on_the_last_beat_of_every_16_bars(rig):
    lp = loop(strobe="end16")
    lit_bars = set()
    for step in range(64 * 16):
        bar = 1 + step / 16
        f = render_autoloop(lp, rig, bar, (bar - 1) * SPB)
        if f["par_rgb_a"].strobe_hz:
            lit_bars.add(int(bar))
    assert lit_bars == {16, 32, 48, 64}


def test_validate_rejects_unknown_names(rig):
    validate_autoloop(loop(), rig)
    for bad in (loop(palette="Nope"), loop(pars="dance"), loop(cob="x"), loop(strobe="always"),
                loop(heads={"position": "nowhere"}), loop(pars_level=2)):
        with pytest.raises(ValueError):
            validate_autoloop(bad, rig)
