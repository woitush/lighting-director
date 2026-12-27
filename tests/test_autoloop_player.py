import pytest

from lightshow.autoloops import BANKS, Player, validate_autoloop
from lightshow.autoloops_bank import autoloop_bank


def named(prefix):
    return [{"name": f"{prefix}{i}"} for i in range(8)]


BANK = {b: named(b[0]) for b in BANKS}


def test_changes_at_every_16_bars_in_order():
    p = Player(BANK)
    p.play("upbeat", 0)
    assert p.current(1.0) == ("upbeat", 0)
    assert p.current(16.9) == ("upbeat", 0)
    assert p.current(17.0) == ("upbeat", 1)
    assert p.current(33.5) == ("upbeat", 2)


def test_starting_mid_phrase_waits_for_the_next_boundary():
    p = Player(BANK)
    p.play("smooth", 3)
    assert p.current(25.0) == ("smooth", 3)
    assert p.current(32.9) == ("smooth", 3)
    assert p.current(33.0) == ("smooth", 4)


def test_repeat_holds_the_same_loop():
    p = Player(BANK)
    p.play("dynamic", 5)
    p.set_repeat(True)
    p.current(1.0)
    assert p.current(50.0) == ("dynamic", 5)


def test_wraps_inside_the_bank_or_moves_to_the_next_bank():
    p = Player(BANK)
    p.play("smooth", 7)
    p.current(1.0)
    assert p.current(17.0) == ("smooth", 0)
    p.set_scope("all")
    p.play("smooth", 7)
    p.current(1.0)
    assert p.current(17.0) == ("random", 0)
    p.play("random", 7)
    p.current(1.0)
    assert p.current(17.0) == ("dynamic", 0)


def test_random_never_repeats_the_same_loop_twice_in_a_row():
    p = Player(BANK, seed=3)
    p.set_mode("random")
    p.play("upbeat", 0)
    seen = [p.current(1.0)]
    for phrase in range(1, 40):
        seen.append(p.current(1.0 + 16 * phrase))
    assert all(a != b for a, b in zip(seen, seen[1:]))
    assert all(b == "upbeat" for b, _ in seen)
    assert len(set(seen)) > 4


def test_next_prev_stop_and_cue_back():
    p = Player(BANK)
    p.play("upbeat", 2)
    p.current(40.0)
    p.next()
    assert p.current(40.5) == ("upbeat", 3)
    p.prev(); p.prev()
    assert p.current(41.0) == ("upbeat", 1)
    assert p.current(10.0) == ("upbeat", 2)          # cue back into an earlier phrase counts as a new phrase
    p.stop()
    assert p.current(11.0) is None


def test_status_tells_what_plays_and_how_long():
    p = Player(BANK)
    p.play("dynamic", 1)
    s = p.status(5.0)
    assert s["on"] and s["bank"] == "dynamic" and s["index"] == 1 and s["name"] == "d1"
    assert s["bars_left"] == pytest.approx(12.0)


def test_status_with_an_empty_bank_does_not_crash():
    p = Player({b: [None] * 8 for b in BANKS})
    s = p.status(3.0)
    assert s["on"] is False and s["name"] is None


def test_bad_choice_rejected():
    p = Player(BANK)
    for bank, index in (("techno", 0), ("upbeat", 8), ("upbeat", "x")):
        with pytest.raises(ValueError):
            p.play(bank, index)
    with pytest.raises(ValueError):
        p.set_mode("shuffle")
    with pytest.raises(ValueError):
        p.set_scope("everything")


def test_bank_has_4_times_8_valid_autoloops(rig):
    bank = autoloop_bank()
    assert list(bank) == list(BANKS)
    names = set()
    for loops in bank.values():
        assert len(loops) == 8
        for loop in loops:
            validate_autoloop(loop, rig)
            names.add(loop["name"])
    assert len(names) == 32
