import pytest

from conftest import angle_deg, normalize, sub
from lightshow.rig import head_direction, head_pan_tilt


def test_layout_and_assignment_give_addresses(rig):
    assert [rig.address(f"par_rgb_{k}", "intensity") for k in "abcd"] == [1, 11, 21, 31]
    assert rig.address("par_rgb_a", "red") == 2
    assert rig.address("head_1", "pan") == 61
    assert rig.address("head_2", "dimmer") == 88
    assert rig.fixtures["laser_rgb"].addresses == range(171, 183)          # all its channels, also the ones without a name


def test_head_pan_tilt_roundtrip(rig, cal):
    fx = rig.fixtures["head_3"]
    for target in [(2.5, 2.0, 0.0), (1.0, 3.5, 0.0), (4.0, 0.5, 1.0)]:
        pan, tilt = head_pan_tilt(fx, cal, target)
        d = head_direction(fx, cal, pan, tilt)
        want = normalize(sub(target, fx.pos))
        assert angle_deg(d, want) < 1.0


def test_unknown_attribute_raises(rig):
    with pytest.raises(KeyError):
        rig.address("par_rgb_a", "pan")


def test_kinds_and_positions(rig):
    assert rig.fixtures["head_1"].kind == "head"
    assert rig.fixtures["fog"].kind == "fog"
    assert rig.fixtures["laser_rgb"].kind == "laser"
    assert rig.fixtures["par_rgbwauv_2"].kind == "par_uv"
    assert rig.fixtures["cob_1"].pos == pytest.approx((7.0, 1.5, 2.6))
    assert rig.crowd_center() == pytest.approx((4.1, 2.25))


def test_the_middle_of_the_floor_follows_the_rooms_walls(rig):
    rig.layout = {**rig.layout, "room": {"width_m": 6.0, "depth_m": 3.0, "ceiling_m": 2.6}}
    assert rig.middle() == (3.0, 1.5, 0.0)


def test_every_lamp_hangs_inside_the_room(rig):
    room = rig.layout["room"]
    for fixture in rig.fixtures.values():
        assert 0 <= fixture.pos[0] <= room["width_m"] and 0 <= fixture.pos[1] <= room["depth_m"], fixture


def test_heads_that_turn_the_other_way_are_aimed_right_too(rig, cal):
    fx, spot = rig.fixtures["head_3"], (2.5, 2.0, 0.0)
    usual = head_pan_tilt(fx, cal, spot)
    cal["head"]["pan_reversed"] = True
    turned = head_pan_tilt(fx, cal, spot)
    assert abs(usual[0] - turned[0]) > 500
    assert angle_deg(head_direction(fx, cal, *turned), normalize(sub(spot, fx.pos))) < 1.0
