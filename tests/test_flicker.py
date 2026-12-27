"""Fast flashing of the whole room through brightness alone keeps to the strobe rules."""
import pytest

from lightshow.flicker import _room, calm, flashes, runs, too_long

SPB = 2.0                                                                # 120 BPM: a bar is 2 s


def blink(per_s, seconds, start=1.0, phase=0.0, tail=8.0):
    """Off and on `per_s` times a second from bar `start`, then steady light."""
    out, period = [[1.0, 1.0]], 1 / per_s / SPB
    for n in range(int(per_s * seconds)):
        a = start + (n + phase) * period
        out += [[a, 1.0], [a, 0.0], [a + period / 2, 0.0], [a + period / 2, 1.0]]
    return {"level": out + [[out[-1][0] + tail, 1.0]], "color": []}


def room(per_s, seconds, **more):
    return {k: blink(per_s, seconds, **more) for k in "abcd"}


def fastest(lamps):
    at = [g[1] * SPB for g in flashes(*_room(lamps, SPB))]
    return max([sum(t <= u < t + 1 for u in at) for t in at] or [0])


def test_a_short_burst_and_slow_pulsing_stay_as_they_are():
    for lamps in (room(8, 1.5), room(2, 20), room(4, 20)):
        assert too_long(lamps, SPB) == 0 and calm(lamps, SPB) == lamps


@pytest.mark.parametrize("per_s", [5.5, 7, 9, 12])
def test_long_fast_flashing_is_thinned_after_the_strobes_two_seconds(per_s):
    lamps = room(per_s, 15)
    assert too_long(lamps, SPB) > 10
    quiet = calm(lamps, SPB)
    assert too_long(quiet, SPB) == 0
    at = [g[1] * SPB - 2 for g in flashes(*_room(quiet, SPB))]
    assert sum(t < 1.7 for t in at) >= int(per_s * 1.5) and len([t for t in at if t > 3]) > 12      # two full seconds, then it still pulses
    assert max(sum(t <= u < t + 1 for u in at) for t in at if t > 3) <= 4


def test_a_second_burst_too_soon_is_calm_from_its_start():
    one, two = blink(8, 1.6, tail=1.0), blink(8, 1.6, start=4.0)
    lamps = {k: {"level": one["level"] + two["level"][1:], "color": []} for k in "abcd"}
    twice = [g for g in runs(flashes(*_room(lamps, SPB)), SPB)]
    assert len(twice) == 2
    assert len(runs(flashes(*_room(calm(lamps, SPB), SPB)), SPB)) == 1


def test_lamps_taking_turns_are_no_strobe():
    lamps = {k: blink(8, 15, phase=n / 4) for n, k in enumerate("abcd")}
    assert too_long(lamps, SPB) == 0 and calm(lamps, SPB) == lamps


def test_a_fragment_played_on_a_faster_track_is_calmed_for_that_tempo(tmp_path, monkeypatch):
    import json
    from lightshow import fragments
    monkeypatch.setattr(fragments, "FOLDER", tmp_path)
    (tmp_path / "x.json").write_text(json.dumps({"name": "x", "bars": 40, "bpm": 120.0, "lamps": room(4, 20)}), encoding="utf-8")
    own, slower, faster = fragments.load("x"), fragments.load("x", 2.4), fragments.load("x", 1.4)
    assert own is slower is fragments.load("x", 2.0) and too_long(own["lamps"], 1.4) > 5
    assert too_long(faster["lamps"], 1.4) == 0 and fragments.load("x", 1.4) is faster


def test_nothing_to_do_with_dark_or_single_points():
    assert calm({"a": {"level": [[1.0, 0.0]], "color": []}}, SPB)["a"]["level"] == [[1.0, 0.0]]
