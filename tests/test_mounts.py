"""The heads as they really hang: at an angle, turned to the room, aimed by hand."""
import copy
import math

import pytest

from conftest import angle_deg, normalize, sub
from lightshow.mounts import fit
from lightshow.rig import head_direction, head_pan_tilt

HEADS = ("head_1", "head_2", "head_3", "head_4")
SPOTS = [(3.5, 2.2, 0.0), (1.0, 2.4, 1.0), (5.6, 3.1, 0.0), (1.6, 3.4, 0.0), (5.2, 0.9, 0.0)]


@pytest.fixture
def hung(rig, cal):
    """Made-up mountings, so the tests do not hang on the owner's numbers."""
    cal = copy.deepcopy(cal)
    cal["head"].update(pan_range_deg=530.0, tilt_range_deg=182.0)
    cal["head"]["mounts"] = {
        h: {"axis_down_deg": 54.0 + i, "side_deg": (0.0 if rig.fixtures[h].pos[0] < 2.5 else 180.0) + turn,
            "pan_zero_deg": 160.0 + 2 * i, "anchors": []}
        for i, (h, turn) in enumerate(zip(HEADS, (-15.0, 14.0, -17.0, 10.0)))}
    return cal


def aimed(rig, cal, spots):
    out = []
    for h in HEADS:
        for spot in [*spots, (*rig.fixtures[h].pos[:2], 0.0)]:
            pan, tilt = head_pan_tilt(rig.fixtures[h], cal, spot)
            out.append({"head": h, "pan": pan, "tilt": tilt, "target": spot})
    return out


def places(rig):
    return {h: rig.fixtures[h].pos for h in HEADS}


@pytest.mark.parametrize("head", HEADS)
def test_aim_and_direction_agree_all_over_the_room(rig, cal, head):
    fx = rig.fixtures[head]
    for x in range(1, 10):
        for y in range(1, 8):
            for z in (0.0, 1.5):
                target = (x * 0.5, y * 0.5, z)
                beam = head_direction(fx, cal, *head_pan_tilt(fx, cal, target))
                assert angle_deg(beam, normalize(sub(target, fx.pos))) < 0.5


def test_fit_finds_the_mounting_and_aims_at_new_spots(rig, cal, hung):
    found = fit(aimed(rig, hung, SPOTS[:3]), places(rig))
    cal["head"].update({k: found[k] for k in ("pan_range_deg", "tilt_range_deg", "mounts")})
    for h in HEADS:
        for spot in SPOTS[3:]:
            beam = head_direction(rig.fixtures[h], hung, *head_pan_tilt(rig.fixtures[h], cal, spot))
            assert angle_deg(beam, normalize(sub(spot, rig.fixtures[h].pos))) < 3


def test_a_hand_aimed_spot_is_hit_as_the_owner_left_it(rig, cal, hung):
    points = aimed(rig, hung, SPOTS[:3])
    points[0]["pan"] += 700                      # about 6 degrees off what the others say
    found = fit(points, places(rig))
    cal["head"].update({k: found[k] for k in ("pan_range_deg", "tilt_range_deg", "mounts")})
    p, fx = points[0], rig.fixtures[points[0]["head"]]
    pan, tilt = head_pan_tilt(fx, cal, p["target"], near=(p["pan"], p["tilt"]))
    assert angle_deg(head_direction(fx, hung, pan, tilt), head_direction(fx, hung, p["pan"], p["tilt"])) < 1.5


def test_fit_without_points_still_answers(rig):
    found = fit([], places(rig))
    assert set(found["mounts"]) == set(HEADS) and found["tilt_range_deg"] == 180


def test_a_lit_head_does_not_swing_round_in_a_small_circle(rig, cal):
    for h in HEADS:
        near, turn = None, 0.0
        for k in range(401):
            a = k / 200 * 2 * math.pi
            spot = (2.6 + 0.8 * math.cos(a), 1.97 + 0.8 * math.sin(a), 0.0)
            now = head_pan_tilt(rig.fixtures[h], cal, spot, near)
            if near:
                turn = max(turn, abs(now[0] - near[0]) / 65535 * cal["head"]["pan_range_deg"])
            near = now
        assert turn < 40


def test_a_spot_out_of_reach_stops_at_the_end(rig, cal):
    fx = rig.fixtures["head_1"]
    pan, tilt = head_pan_tilt(fx, cal, (fx.pos[0], fx.pos[1], 5.0))
    assert tilt in (0, 65535) and 0 <= pan <= 65535
