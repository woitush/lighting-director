import copy

from lightshow.effects import FixtureState
from lightshow.engine import to_dmx
from lightshow.palettes import PALETTES
from lightshow.safety import guard


def test_uv_goes_to_channel_7_of_rgbwauv(rig, cal):
    dmx = to_dmx({"par_rgbwauv_1": FixtureState(intensity=1.0, uv=1.0)}, rig, cal)
    assert dmx[41 - 1 + 6] == 255
    assert dmx[41 - 1] == 255


def test_fog_stays_off_until_verified(rig, locked):
    assert to_dmx({"fog": FixtureState(intensity=1.0)}, rig, locked)[190:197] == bytes(7)


def test_fog_written_when_verified(rig, cal):
    verified = copy.deepcopy(cal)
    verified["fog"]["verified"] = True
    dmx = to_dmx({"fog": FixtureState(intensity=1.0)}, rig, verified)
    assert dmx[190] == verified["fog"]["on"]
    assert dmx[191:197] == bytes(6)


def test_guard_zeroes_every_channel_of_the_fog_and_the_lasers(rig, locked):
    out = guard(bytes([200]) * 512, locked, rig)
    assert out[190:197] == bytes(7) and out[160:168] == bytes(8) and out[170:182] == bytes(12)
    assert out[189] == 200 and out[197] == 200 and out[30] == 200


def test_guard_lets_verified_fog_through(rig, cal):
    verified = copy.deepcopy(cal)
    verified["fog"]["verified"] = True
    assert guard(bytes([200]) * 512, verified, rig)[190] == 200


def test_a_laser_in_a_show_sends_exactly_the_setting_he_approved(rig, cal):
    assert {e["laser"] for e in cal["lasers"]["approved"]} == {"laser_green", "laser_rgb"}
    for look in cal["lasers"]["approved"]:
        key, laser = look["laser"], rig.fixtures[look["laser"]]
        dmx = guard(to_dmx({key: FixtureState(intensity=0.2)}, rig, cal), cal, rig)
        first = laser.start - 1
        assert list(dmx[first:first + laser.width]) == list(look["channels"].values())
        assert not any(dmx[:first]) and not any(dmx[first + laser.width:])
        assert not any(to_dmx({key: FixtureState(intensity=0.0)}, rig, cal))


def test_eight_move_palettes():
    assert len(PALETTES) == 8 and "Deep Red" in PALETTES
    assert len(PALETTES["Ice Blue"]["par_colors"]) == 6
