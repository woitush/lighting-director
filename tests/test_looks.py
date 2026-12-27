import pytest

from conftest import angle_deg, sub
from lightshow.effects import FixtureState
from lightshow.looks import Deck, load_bank, validate_look
from lightshow.looks_bank2 import bank2
from lightshow.moves import move_direction

SPB = 240 / 140                     # seconds per bar at 140 BPM


def frame_of(rig, level=0.5):
    return {k: FixtureState(intensity=level) for k in rig.fixtures}


def bank_with(*looks):
    slots = list(looks) + [None] * (32 - len(looks))
    return {"1": slots, "2": [None] * 32, "3": [None] * 32, "4": [None] * 32}


RED = {"name": "Red", "mode": "toggle", "parts": [{"set": "color", "colors": {"par_rgb_a": "#ff0000"}}]}
BLUE = {"name": "Blue", "mode": "toggle", "parts": [{"set": "color", "colors": {"par_rgb_a": "#0000ff"}}]}
DIM = {"name": "Dim", "mode": "toggle", "parts": [{"set": "intensity", "levels": {"par_rgb_a": 0.1}}]}
STROBE = {"name": "Strobe", "mode": "hold",
          "parts": [{"set": "strobe", "fixtures": ["par_rgb_a"], "hz": 8, "level": 1.0, "color": "#ffffff"}]}
FOG = {"name": "Fog", "mode": "hold", "parts": [{"set": "fog", "level": 1.0}]}
MOVE = {"name": "Circle", "mode": "toggle",
        "parts": [{"set": "move", "position": "center", "motion": "circle", "cycle": 1, "step": False,
                   "phase": "together", "size": "medium"}]}
GOBO = {"name": "Gobo", "mode": "toggle", "parts": [], "disabled": "kanał gobo niesprawdzony"}


def apply(deck, rig, now, frame=None, seconds=0.0):
    frame = frame or frame_of(rig)
    deck.apply(frame, rig, bar=1.0 + seconds / SPB, seconds=seconds, now=now)
    return frame


def test_color_look_changes_colour_not_level(rig):
    deck = Deck(bank_with(RED), SPB)
    deck.toggle("1", 0, now=0.0)
    f = apply(deck, rig, 0.0)
    assert f["par_rgb_a"].color == (1.0, 0.0, 0.0) and f["par_rgb_a"].intensity == 0.5
    assert f["par_rgb_b"].color == (1.0, 1.0, 1.0)


def test_later_look_wins_and_toggle_off_restores(rig):
    deck = Deck(bank_with(RED, BLUE, DIM), SPB)
    deck.toggle("1", 0, now=0.0)
    deck.toggle("1", 1, now=0.1)
    deck.toggle("1", 2, now=0.2)
    f = apply(deck, rig, 0.3)
    assert f["par_rgb_a"].color == (0.0, 0.0, 1.0) and f["par_rgb_a"].intensity == pytest.approx(0.1)
    deck.toggle("1", 1, now=0.4)
    assert apply(deck, rig, 0.5)["par_rgb_a"].color == (1.0, 0.0, 0.0)


def test_hidden_look_stays_listed_but_does_nothing(rig):
    deck = Deck(bank_with(RED), SPB)
    deck.toggle("1", 0, now=0.0)
    deck.hide("1", 0, True)
    assert apply(deck, rig, 0.1)["par_rgb_a"].color == (1.0, 1.0, 1.0)
    assert deck.status(0.1)["active"][0]["hidden"] is True
    deck.clear()
    assert deck.status(0.1)["active"] == []


def test_move_look_sets_only_targets(rig):
    deck = Deck(bank_with(MOVE), SPB)
    deck.toggle("1", 0, now=0.0)
    f = apply(deck, rig, 0.0, seconds=SPB / 4)                     # one beat in
    assert f["head_1"].intensity == 0.5
    expected = move_direction(rig, "head_1", MOVE["parts"][0], beats=1.0)
    assert angle_deg(sub(f["head_1"].target, rig.fixtures["head_1"].pos), expected) < 0.1


def test_hold_look_ends_without_keepalive(rig):
    deck = Deck(bank_with(STROBE), SPB)
    assert deck.press("1", 0, now=0.0)
    deck.keepalive("1", 0, now=0.5)
    assert deck.status(0.9)["active"]
    assert deck.status(1.2)["active"] == []                         # 0.6 s after the last keepalive


def test_strobe_flickers(rig):
    deck = Deck(bank_with(STROBE), SPB)
    deck.press("1", 0, now=0.0)
    on = apply(deck, rig, 0.0, seconds=0.01)["par_rgb_a"].intensity
    off = apply(deck, rig, 0.0, seconds=0.1)["par_rgb_a"].intensity   # 8 Hz: 0.8 of a cycle → off
    assert on == 1.0 and off == 0.0


def test_fog_at_most_10s(rig):
    deck = Deck(bank_with(FOG), SPB)
    deck.press("1", 0, now=0.0)
    t = 0.0
    while t < 9.9:
        deck.keepalive("1", 0, now=t)
        t += 0.3
    assert apply(deck, rig, 9.8)["fog"].intensity == 1.0
    assert deck.status(10.1)["active"] == []
    assert deck.status(10.1)["pause"]["fog"] > 0


def test_toggle_and_hold_modes_are_not_mixed(rig):
    deck = Deck(bank_with(RED, STROBE), SPB)
    with pytest.raises(ValueError):
        deck.press("1", 0, now=0.0)
    with pytest.raises(ValueError):
        deck.toggle("1", 1, now=0.0)


def test_disabled_and_empty_pads_do_not_start(rig):
    deck = Deck(bank_with(GOBO), SPB)
    with pytest.raises(ValueError):
        deck.toggle("1", 0, now=0.0)
    with pytest.raises(ValueError):
        deck.toggle("1", 5, now=0.0)
    with pytest.raises(ValueError):
        deck.toggle("9", 0, now=0.0)


def test_validate_rejects_bad_looks(rig):
    validate_look(RED, rig)
    for bad in ({"name": "x", "mode": "loop", "parts": []},
                {"name": "x", "mode": "toggle", "parts": [{"set": "colour"}]},
                {"name": "x", "mode": "toggle", "parts": [{"set": "color", "colors": {"nope": "#fff"}}]},
                {"name": "x", "mode": "hold", "parts": [{"set": "strobe", "fixtures": ["par_rgb_a"], "hz": 30}]}):
        with pytest.raises(ValueError):
            validate_look(bad, rig)


def test_bank2_has_32_valid_looks(rig, tmp_path):
    looks = bank2()
    assert len(looks) == 32
    names = [look["name"] for look in looks]
    assert names[0] == "Ice Blue" and names[8] == "Slow Circle" and names[14] == "Aim Left" and names[31] == "Special FX Mute"
    for look in looks:
        validate_look(look, rig)
    path = tmp_path / "bank.json"
    import json
    path.write_text(json.dumps({"banks": {"1": [None] * 32, "2": looks, "3": [None] * 32, "4": [None] * 32}}), encoding="utf-8")
    assert load_bank(path, rig)["2"][0]["name"] == "Ice Blue"
