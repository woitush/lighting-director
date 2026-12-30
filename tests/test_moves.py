import math

import pytest

from conftest import angle_deg, sub
from lightshow.effects import EFFECTS, Ctx, FixtureState, HEADS
from lightshow.rig import CONSOLE_Z
from lightshow.moves import CYCLES, MOTIONS, PHASES, POSITIONS, SIZES, base_direction, check, move_direction, _opposite_pairs


def spec(**kw):
    out = {"position": "center", "motion": "stop", "cycle": 1, "step": False, "phase": "together", "size": "medium"}
    out.update(kw)
    return out


def test_names_match_the_buttons():
    assert POSITIONS == ("center", "dj", "crossed", "up", "down", "fan", "decenter", "left", "right", "cross_fan", "pillar_pairs")
    assert MOTIONS == ("stop", "circle", "eight", "pan", "tilt", "wave", "stagger_sweep")
    assert CYCLES == (4, 2, 1, 0.5, 0.25)
    assert PHASES == ("together", "mirror", "alternate", "wave")
    assert SIZES == {"small": 10, "medium": 20, "large": 35}


def test_center_and_dj_aim_at_their_points(rig):
    cx, cy = rig.crowd_center()
    dx, dy = rig.console()
    for head in HEADS:
        pos = rig.fixtures[head].pos
        assert angle_deg(base_direction(rig, "center", head), sub((cx, cy, 0.0), pos)) < 1
        assert angle_deg(base_direction(rig, "dj", head), sub((dx, dy, CONSOLE_Z), pos)) < 1


def test_left_and_right_aim_at_quarter_points(rig):
    zone = rig.layout["crowd_zone"]
    _, cy = rig.crowd_center()
    span = zone["x2"] - zone["x1"]
    for name, fraction in (("left", 0.25), ("right", 0.75)):
        point = (zone["x1"] + fraction * span, cy, 0.0)
        for head in HEADS:
            assert angle_deg(base_direction(rig, name, head), sub(point, rig.fixtures[head].pos)) < 1


def test_up_points_up_down_points_down(rig):
    for head in HEADS:
        assert base_direction(rig, "up", head)[2] > 0.8
        assert base_direction(rig, "down", head) == pytest.approx((0.0, 0.0, -1.0))


def test_crossed_heads_aim_at_the_other_half(rig):
    half = rig.layout["room"]["width_m"] / 2
    for head in HEADS:
        x = rig.fixtures[head].pos[0]
        d = base_direction(rig, "crossed", head)
        assert (d[0] > 0) == (x < half)


def test_fan_targets_spread_across_width(rig):
    def floor_x(head):
        pos, d = rig.fixtures[head].pos, base_direction(rig, "fan", head)
        return pos[0] + d[0] * (pos[2] / -d[2])
    xs = [floor_x(h) for h in HEADS]
    assert len({round(x, 2) for x in xs}) == 4
    order = sorted(HEADS, key=lambda h: rig.fixtures[h].pos[0])
    assert [floor_x(h) for h in order] == sorted(xs)


def test_decenter_points_away_from_centre(rig):
    cx, cy = rig.crowd_center()
    for head in HEADS:
        x, y, _ = rig.fixtures[head].pos
        d = base_direction(rig, "decenter", head)
        assert d[0] * (x - cx) + d[1] * (y - cy) > 0


def test_cross_fan_has_two_crossings_at_different_depths_and_heights(rig):
    room = rig.layout["room"]
    zone = rig.layout["crowd_zone"]
    crossings = []
    for pair, height in zip(_opposite_pairs(rig), (0.73, 0.57)):
        points = []
        for head in pair:
            point = rig.fixtures[head].pos
            beam = base_direction(rig, "cross_fan", head)
            travel = (room["ceiling_m"] * height - point[2]) / beam[2]
            assert travel > 0
            points.append(tuple(p + d * travel for p, d in zip(point, beam)))
        assert points[0] == pytest.approx(points[1])
        assert zone["x1"] < points[0][0] < zone["x2"]
        crossings.append(points[0])
    assert crossings[0][1] < crossings[1][1] and crossings[0][2] > crossings[1][2]


def test_pillars_stand_nearly_vertical_over_distinct_inside_floor_points(rig):
    room = rig.layout["room"]
    points = []
    for head in HEADS:
        x, y, z = rig.fixtures[head].pos
        dx, dy, dz = base_direction(rig, "pillar_pairs", head)
        assert dz < -0.98
        floor = x - dx * z / dz, y - dy * z / dz
        assert 0.25 < floor[0] < room["width_m"] - 0.25
        assert 0.25 < floor[1] < room["depth_m"] - 0.25
        points.append(floor)
    assert len(set(points)) == len(HEADS)


def test_sweep_starts_the_back_pair_a_beat_later_without_a_jump(rig):
    s = check(spec(position="cross_fan", motion="stagger_sweep"))
    front, back = _opposite_pairs(rig)
    for head in front:
        origin = base_direction(rig, "cross_fan", head)
        assert move_direction(rig, head, s, 0.0) == pytest.approx(origin)
        assert angle_deg(move_direction(rig, head, s, 1.0), origin) > 12
    for head in back:
        origin = base_direction(rig, "cross_fan", head)
        assert move_direction(rig, head, s, 1.0) == pytest.approx(origin)
        assert angle_deg(move_direction(rig, head, s, 2.0), origin) > 12
    for head in HEADS:
        assert move_direction(rig, head, s, 0.0) == pytest.approx(move_direction(rig, head, s, 4.0))


def test_motion_size_matches_angle(rig):
    base = base_direction(rig, "center", "head_1")
    for size, degrees in SIZES.items():
        moved = move_direction(rig, "head_1", spec(motion="pan", size=size), beats=1.0)   # φ = π/2
        assert angle_deg(moved, base) == pytest.approx(degrees, abs=0.5)


def test_vertical_base_still_moves(rig):
    for position in ("up", "down"):
        base = base_direction(rig, position, "head_2")
        moved = move_direction(rig, "head_2", spec(position=position, motion="pan"), beats=1.0)
        assert angle_deg(moved, base) > 5


def test_step_holds_between_jumps(rig):
    s = spec(motion="circle", step=True)
    a = move_direction(rig, "head_1", s, beats=0.1)
    b = move_direction(rig, "head_1", s, beats=0.9)
    c = move_direction(rig, "head_1", s, beats=1.1)
    assert a == pytest.approx(b)
    assert angle_deg(a, c) > 5


def test_alternate_and_wave_phases(rig):
    base = base_direction(rig, "down", "head_1")
    alt = [move_direction(rig, h, spec(position="down", motion="pan", phase="alternate"), beats=1.0) for h in HEADS]
    assert alt[0][0] * alt[1][0] < 0                       # heads 1 and 2 swing to opposite sides
    wave = [move_direction(rig, h, spec(position="down", motion="circle", phase="wave"), beats=0.0) for h in HEADS]
    assert len({tuple(round(v, 3) for v in d) for d in wave}) == 4
    assert base == pytest.approx((0.0, 0.0, -1.0))


def test_mirror_swings_right_heads_the_other_way(rig):
    s = spec(position="down", motion="pan", phase="mirror")
    left = move_direction(rig, "head_1", s, beats=1.0)        # x ≈ 0
    right = move_direction(rig, "head_4", s, beats=1.0)       # at the far wall
    assert left[0] * right[0] < 0


def test_move_effect_sets_heads_white_targets(rig):
    frame = {key: FixtureState() for key in rig.fixtures}
    params = spec(motion="circle") | {"level": 0.9, "color": "#ffffff"}
    EFFECTS["move"](Ctx(rig, frame, params, bar=3.25, item=None))
    for head in HEADS:
        state = frame[head]
        assert state.intensity == pytest.approx(0.9) and state.color == (1.0, 1.0, 1.0)
        expected = move_direction(rig, head, params, beats=9.0)
        assert angle_deg(sub(state.target, rig.fixtures[head].pos), expected) < 0.1
    assert frame["par_rgb_a"].intensity == 0


# ---- FALA: a Mexican wave, heads dip top-to-bottom one after another (1, 2, 3, 4)

def _below_base(rig, head, beats):
    """How far the beam is tilted down from its position (positive = lower than base)."""
    base = base_direction(rig, "center", head)
    d = move_direction(rig, head, spec(motion="wave", size="large"), beats)
    return base[2] - d[2]


def test_wave_rests_up_between_dips(rig):
    for head in HEADS:
        assert _below_base(rig, head, 0.0) < -0.1               # cycle start: everybody waits up high


def test_wave_dips_head_1_first_then_head_2(rig):
    from lightshow.moves import WAVE_DIP, WAVE_STAGGER
    mid = lambda k: 4 * (k * WAVE_STAGGER + WAVE_DIP / 2)     # beats to the middle of head k's dip (1-bar cycle)
    assert _below_base(rig, "head_1", mid(0)) > 0.1
    assert _below_base(rig, "head_2", mid(1)) > 0.1
    assert _below_base(rig, "head_4", mid(3)) > 0.1
    assert _below_base(rig, "head_1", mid(3)) < -0.1           # head 1 is back up by then


def test_wave_head_4_starts_before_head_1_is_back(rig):
    from lightshow.moves import WAVE_STAGGER
    rest = {h: _below_base(rig, h, 0.0) for h in HEADS}
    just_after_4_starts = 4 * (3 * WAVE_STAGGER + 0.04)
    for head in HEADS:                                         # all four are moving at once
        assert _below_base(rig, head, just_after_4_starts) > rest[head] + 0.01, head
