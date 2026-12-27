import pytest

from lightshow.grid import Grid


def test_bars_and_seconds():
    g = Grid(140, 0.07)                                   # a bar lasts 240 / 140 s
    assert g.seconds_at(1) == pytest.approx(0.07)
    assert g.seconds_at(9) == pytest.approx(0.07 + 8 * 240 / 140)
    assert g.bar_at(g.seconds_at(41.5)) == pytest.approx(41.5)


def test_before_the_first_beat_is_before_bar_1():
    assert Grid(140, 0.07).bar_at(0.0) < 1.0
