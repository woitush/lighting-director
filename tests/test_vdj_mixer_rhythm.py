from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import xml.etree.ElementTree as ET

import pytest

from lightshow.crossfade import Pour
from lightshow.effects import FixtureState
from lightshow.vdj_filter import FilterResponse, filter_active
from lightshow.vdj_follow import Follower
from lightshow.vdj_midi import (BASES, CROSSFADER, EFFECTIVE_STEM_BASES, EXTENDED_MIXER_BASES, EXTENDED_READY_OFFSET,
                               FILTER_LABEL_OFFSET, FILTER_LABEL_SIZE, FILTER_SWITCH, MIXER_CONTROLS, STEM_CONTROLS,
                               Deck, DeckFeed, frequency_controls_known, frequency_gains, stem_availability, stem_mix)


A, B = "deck-a.wav", "deck-b.wav"


def tick(follower, now):
    for deck in follower.feed.decks.values():
        if deck.playing:
            deck.time_ms = round(1000 * now)
            deck.time_at = now
    follower.follow(now, now, True)
    follower.other(now)


def two_decks():
    follower = Follower(A)
    follower.bar_of = lambda path, seconds: 1 + seconds / 2
    first, second = follower.feed.decks.values()
    for deck, path in zip((first, second), (A, B)):
        deck.path, deck.playing, deck.audible, deck.fader = path, True, True, 1.0
    follower.feed.crossfader = 0.5
    tick(follower, 0.0)
    tick(follower, 0.1)
    assert follower.lead == 1
    return follower


def test_optional_queries_and_midi_offsets_match_without_affecting_faders():
    feed = DeckFeed()
    assert all(not d.mixer and d.stems_ready is None for d in feed.decks.values())
    feed.short(0xB0, CROSSFADER, 64, 0.0)
    vdj = Path(__file__).resolve().parents[1] / "vdj"
    device = {m.attrib["name"]: m.attrib for m in ET.parse(vdj / "Lightshow.xml").getroot()}
    mappings = {m.attrib["value"]: m.attrib["action"] for m in ET.parse(vdj / "Lightshow_mapper.xml").getroot()}
    actions = ("eq_high", "eq_mid", "eq_low", "filter", "stem 'FreqLo'", "stem 'Kick'")
    for number, base in BASES.items():
        for offset, (control, action) in enumerate(zip(MIXER_CONTROLS, actions), 10):
            name = f"{control.upper()}_{number}"
            assert int(device[name]["cc"], 16) == base + offset
            assert mappings[name] == f"deck {number} {action}"
            feed.short(0xB0, base + offset, 64 if control != "kick" else 0, 0.1)
        name = f"STEMS_READY_{number}"
        assert int(device[name]["note"], 16) == base + 2
        assert mappings[name] == f"deck {number} has_stems 'ready'"
        feed.short(0x90, base + 2, 127, 0.2)
        assert feed.decks[number].stems_ready
        assert feed.decks[number].mixer["kick"] == 0
        assert feed.decks[number].mixer["freq_low"] == 0.5
        assert feed.loudness(number) == 1.0
        assert not feed.decks[number].playing
        feed.short(0x80, base + 2, 0, 0.3)
        assert feed.decks[number].stems_ready is False


def test_color_fx_mapper_labels_and_switch_use_distinct_midi_messages():
    follower = Follower(A)
    vdj = Path(__file__).resolve().parents[1] / "vdj"
    device = {m.attrib["name"]: m.attrib for m in ET.parse(vdj / "Lightshow.xml").getroot()}
    mappings = {m.attrib["value"]: m.attrib["action"] for m in ET.parse(vdj / "Lightshow_mapper.xml").getroot()}
    for cc, number in FILTER_SWITCH.items():
        enabled, named = f"FILTER_ENABLED_{number}", f"FILTER_FX_{number}"
        assert int(device[enabled]["cc"], 16) == cc and device[enabled]["sendstatic"] == "true"
        assert mappings[enabled] == f"deck {number} filter_activate"
        assert mappings[named] == f"deck {number} filter_label 'name'"
        msg = bytes.fromhex(device[named]["sysex"])
        assert msg == bytes((0xF0, 0x7D, FILTER_LABEL_OFFSET + number)) + b" " * FILTER_LABEL_SIZE + b"\xF7"
        assert int(device[named]["offset"]) == 3 and int(device[named]["size"]) == FILTER_LABEL_SIZE
        assert follower.feed.decks[number].filter_enabled is None
        follower.feed.sysex(msg[:3] + b"Filtr".ljust(FILTER_LABEL_SIZE) + msg[-1:], 0.1)
        deck = follower.feed.decks[number]
        assert deck.filter_fx == "Filtr" and deck.path is None and not filter_active(deck)
        follower.feed.short(0xB0, cc, 127, 0.2)
        assert filter_active(deck)
        assert follower.rhythm_status()["telemetry"][str(number)] == {
            "filter_enabled": True, "filter_fx": "Filtr", "filter_confirmed": True,
        }
        follower.feed.short(0xB0, cc, 0, 0.3)
        assert not filter_active(deck, armed=True)
        follower.feed.sysex(msg[:3] + b"Echo\xF7", 0.4)
        assert deck.filter_fx == "Echo" and deck.path is None
        follower.feed.sysex(msg[:3] + b"crap" * 10 + msg[-1:], 0.5)
        assert deck.filter_fx == "Echo" and deck.path is None
        follower.feed.sysex(msg[:3] + msg[-1:], 0.6)
        assert deck.filter_fx == "" and not filter_active(deck, armed=True)


def test_filter_activity_requires_confirmation_or_explicit_fallback():
    deck = Deck(mixer={"filter": 1.0})
    assert not filter_active(deck) and filter_active(deck, armed=True)
    for effect in ("Echo", "Noise", "Filter Echo", ""):
        deck.filter_fx, deck.filter_enabled = effect, True
        assert not filter_active(deck, armed=True)
    deck.filter_fx, deck.filter_enabled = "Filter", False
    assert not filter_active(deck, armed=True)
    deck.filter_enabled = True
    assert filter_active(deck)


def test_filter_eases_each_deck_toward_only_the_affected_accents():
    response = FilterResponse()
    high_pass = Deck(mixer={"filter": 1.0}, filter_enabled=True, filter_fx="FILTER")
    low_pass = Deck(mixer={"filter": 0.0}, filter_enabled=True, filter_fx="Filter")
    neutral = {"kick": 1.0, "clap": 1.0, "hat": 1.0}
    assert response.step(1, high_pass, 0.0) == response.step(2, low_pass, 0.0) == neutral
    stripping_bass = response.step(1, high_pass, 0.10)
    stripping_treble = response.step(2, low_pass, 0.10)
    assert 0 < stripping_bass["kick"] < stripping_bass["clap"] < stripping_bass["hat"] == 1
    assert 0 < stripping_treble["hat"] < stripping_treble["clap"] < stripping_treble["kick"] == 1
    held = response.step(1, high_pass, 0.5)
    assert held["kick"] < stripping_bass["kick"]
    high_pass.filter_fx = "Echo"
    assert held["kick"] < response.step(1, high_pass, 0.6, armed=True)["kick"] < 1
    assert response.step(1, high_pass, 2.0) == pytest.approx(neutral, abs=0.001)
    low_pass.mixer["filter"] = 0.48
    assert response.step(2, low_pass, 2.0) == pytest.approx(neutral, abs=0.001)


def load(feed, number, path, now):
    feed.sysex(bytes((0xF0, 0x7D, number)) + path.encode().ljust(120) + b"\xF7", now)


def stems(feed, number, now, amounts):
    for name, value in amounts.items():
        feed.short(0xB0, EFFECTIVE_STEM_BASES[number] + STEM_CONTROLS.index(name), value, now)
    feed.short(0xB0, EXTENDED_MIXER_BASES[number] + EXTENDED_READY_OFFSET, 127, now)


def test_extended_mapper_uses_explicit_frequency_amounts_and_effective_component_queries():
    feed = DeckFeed()
    vdj = Path(__file__).resolve().parents[1] / "vdj"
    device = {m.attrib["name"]: m.attrib for m in ET.parse(vdj / "Lightshow.xml").getroot()}
    mappings = {m.attrib["value"]: m.attrib["action"] for m in ET.parse(vdj / "Lightshow_mapper.xml").getroot()}
    neutral = {"low": 1.0, "mid": 1.0, "high": 1.0}
    for number, base in EXTENDED_MIXER_BASES.items():
        deck = feed.decks[number]
        assert frequency_gains(deck) == neutral and not frequency_controls_known(deck)
        deck.mixer.update(eq_high=0, eq_mid=0, eq_low=0)
        assert frequency_gains(deck) == neutral
        for offset, (band, vdj_name) in enumerate((("mid", "FreqMid"), ("high", "FreqHi"))):
            key = f"FREQ_{band.upper()}_{number}"
            assert int(device[key]["cc"], 16) == base + offset
            assert mappings[key] == f"deck {number} stem '{vdj_name}'"
            feed.short(0xB0, base + offset, 32 if band == "mid" else 0, 0.0)
        assert frequency_controls_known(deck)
        assert frequency_gains(deck) == {"low": 1.0, "mid": 64 / 127, "high": 0.0}
        key = f"STEM_LEVELS_READY_{number}"
        assert int(device[key]["cc"], 16) == base + EXTENDED_READY_OFFSET
        assert mappings[key] == f"deck {number} has_stems 'ready'"
        for offset, vdj_name in enumerate(("Kick", "HiHat", "Bass", "Instru", "Vocal", "Rhythm")):
            key = f"HEARD_{vdj_name.upper()}_{number}"
            assert int(device[key]["cc"], 16) == EFFECTIVE_STEM_BASES[number] + offset
            assert mappings[key] == f"deck {number} mute_stem '{vdj_name}' ? constant 0% : deck {number} stem '{vdj_name}'"


@pytest.mark.parametrize("amounts, expected", [
    ((0, 0, 0, 0, 64, 0), "acap"),
    ((64, 64, 0, 0, 0, 64), "beat"),
    ((0, 0, 64, 64, 0, 0), "instru"),
    ((64, 64, 64, 64, 0, 64), "instrumental"),
    ((64, 64, 64, 64, 64, 64), "full"),
    ((64, 64, 0, 0, 64, 64), "mixed"),
])
def test_stem_mix_depends_on_actual_levels_instead_of_linked_or_selected_knobs(amounts, expected):
    follower = Follower(A)
    feed = follower.feed
    deck = feed.decks[1]
    load(feed, 1, A, 0.0)
    stems(feed, 1, 0.05, dict(zip(STEM_CONTROLS, amounts)))
    assert stem_mix(deck) == expected
    assert follower.rhythm_status()["telemetry"]["1"]["stem_mix"] == expected
    feed.short(0xB0, EXTENDED_MIXER_BASES[1] + EXTENDED_READY_OFFSET, 0, 0.06)
    assert stem_mix(deck) is None and stem_availability(deck) == {}


def test_deck_mix_persists_across_loads_until_virtualdj_changes_it_and_requires_a_ready_track():
    feed = DeckFeed()
    deck = feed.decks[1]
    load(feed, 1, A, 0.0)
    stems(feed, 1, 0.05, dict(zip(STEM_CONTROLS, (0, 0, 0, 0, 64, 0))))
    assert stem_mix(deck) == "acap"
    load(feed, 1, B, 1.0)
    assert stem_mix(deck) == "acap"  # unchanged live deck controls may not be sent again
    feed.short(0xB0, EXTENDED_MIXER_BASES[1] + EXTENDED_READY_OFFSET, 0, 1.01)
    assert stem_mix(deck) is None and stem_availability(deck) == {}
    stems(feed, 1, 1.03, {"kick": 64, "hihat": 64, "bass": 64, "instru": 64})
    assert stem_mix(deck) == "full"
    load(feed, 1, "", 1.05)
    assert stem_mix(deck) is None and stem_availability(deck) == {}


def test_auto_at_equal_faders_takes_beat_from_instrumental_and_preserves_manual_choice():
    follower = two_decks()
    stems(follower.feed, 1, 0.1, dict(zip(STEM_CONTROLS, (0, 0, 0, 0, 64, 0))))
    stems(follower.feed, 2, 0.1, dict(zip(STEM_CONTROLS, (64, 64, 64, 64, 0, 64))))
    assert follower.rhythm(0.1) == 1 and follower.rhythm_status()["pending"] == 2
    for now in (0.6, 1.1, 1.6, 2.01):
        tick(follower, now)
        actual = follower.rhythm(now)
    assert actual == 2 and follower.lead == 1 and follower.seen(1) == 0.5
    assert follower.rhythm(2.01, "a") == 2
    tick(follower, 2.51)
    assert follower.rhythm(2.51, "a") == 1 and follower.lead == 1


def test_confirmed_acap_yields_rhythm_to_the_other_audible_deck_while_its_stems_are_unknown():
    follower = two_decks()
    stems(follower.feed, 1, 0.1, dict(zip(STEM_CONTROLS, (0, 0, 0, 0, 64, 0))))
    assert follower.rhythm(0.1) == 1 and follower.rhythm_status()["pending"] == 2
    for now in (0.6, 1.1, 1.6, 2.01):
        tick(follower, now)
        actual = follower.rhythm(now)
    assert actual == 2 and follower.lead == 1 and follower.seen(1) == 0.5


def test_manual_rhythm_switches_on_a_beat_and_keeps_visual_blend():
    follower = two_decks()
    assert follower.rhythm(0.1, "b") == 1
    assert follower.rhythm_status("b") == {"mode": "b", "deck": 1, "pending": 2, "telemetry": {"1": {}, "2": {}}}
    tick(follower, 0.4)
    assert follower.rhythm(0.4, "b") == 1
    tick(follower, 0.55)
    assert follower.rhythm(0.55, "b") == 2
    assert follower.lead == 1 and follower.seen(1) == 0.5
    assert follower.rhythm(0.55) == 2  # returning to Auto also waits for a boundary
    tick(follower, 0.9)
    assert follower.rhythm(0.9) == 2
    tick(follower, 1.4)
    tick(follower, 1.9)
    tick(follower, 2.01)
    assert follower.rhythm(2.01) == 1


def test_frequency_low_reliable_stems_and_hysteresis_at_the_middle():
    follower = two_decks()
    a, b = follower.feed.decks.values()
    a.mixer.update(eq_low=0, filter=1, kick=0)
    b.mixer.update(eq_low=0.5, filter=0.5, kick=0.5)
    assert follower.rhythm(0.1) == 1  # generic EQ is mode-dependent, stem is unready, filter may be Color FX
    assert follower.rhythm_status()["pending"] is None
    a.stems_ready = b.stems_ready = True
    assert follower.rhythm(0.1) == 1 and follower.rhythm_status()["pending"] == 2
    for now in (0.6, 1.1, 1.6, 2.01):
        tick(follower, now)
        actual = follower.rhythm(now)
    assert actual == 2 and follower.lead == 1 and follower.seen(2) == 0.5

    a.mixer.update(freq_low=0.40, kick=0.5)
    b.mixer.update(freq_low=0.39)
    assert follower.rhythm(2.01) == 2 and follower.rhythm_status()["pending"] is None
    b.mixer["freq_low"] = 0.1
    assert follower.rhythm(2.01) == 2 and follower.rhythm_status()["pending"] == 1
    for now in (2.5, 3.0, 3.5, 4.01):
        tick(follower, now)
        actual = follower.rhythm(now)
    assert actual == 1


def test_short_knob_move_does_not_change_rhythm_and_single_deck_takes_over():
    follower = two_decks()
    a, b = follower.feed.decks.values()
    a.mixer["freq_low"], b.mixer["freq_low"] = 0.1, 0.5
    assert follower.rhythm(0.1) == 1
    assert follower.rhythm_status()["pending"] == 2
    a.mixer["freq_low"] = 0.5
    tick(follower, 0.35)
    assert follower.rhythm(0.35) == 1 and follower.rhythm_status()["pending"] is None
    a.playing = False
    tick(follower, 0.4)
    assert follower.rhythm(0.4, "a") == 2
    b.playing = False
    tick(follower, 0.5)
    assert follower.rhythm(0.5, "a") is None


def test_missing_grid_uses_a_short_stable_delay():
    follower = two_decks()
    follower.bar_of = lambda path, seconds: None
    assert follower.rhythm(0.1, "b") == 1
    tick(follower, 0.25)
    assert follower.rhythm(0.25, "b") == 1
    tick(follower, 0.45)
    assert follower.rhythm(0.45, "b") == 2


def test_secondary_rhythm_delta_is_immediate_without_affecting_other_controls():
    kinds = {"pars": "par", "protected": "cob", "head": "head", "laser": "laser"}
    rig = SimpleNamespace(fixtures={key: SimpleNamespace(kind=kind) for key, kind in kinds.items()})
    base = {key: FixtureState(color=(0, 0, 1), intensity=0.2, target=(0, 1, 0)) for key in kinds}
    lead = {key: FixtureState(color=(1, 0, 0), intensity=0.2, target=(1, 0, 0)) for key in kinds}
    lead["laser"].look = "Lead only"
    lead["protected"].strobe_hz = 6
    accented = deepcopy(base)
    for state in accented.values():
        state.intensity = 0.8
        state.target = (0, 0, 1)
    pour = Pour()
    pour.soften(B, base, 0.0)
    pour.soften(B, base, 0.02, rhythm_frame=accented)
    mixed = deepcopy(lead)
    pour.into(mixed, base, 0.5, rig, 0.02)
    assert mixed["pars"].intensity == pytest.approx(0.5)
    assert mixed["pars"].color == pytest.approx((0.2, 0, 0.8))
    assert mixed["protected"].intensity == pytest.approx(0.2) and mixed["protected"].strobe_hz == 6
    assert mixed["head"].target == (1, 0, 0) and mixed["head"].intensity == pytest.approx(0.2)
    assert mixed["laser"] == lead["laser"]

    pour.soften(B, base, 0.04)
    later = deepcopy(lead)
    pour.into(later, base, 0.5, rig, 0.04)
    assert later["pars"].intensity == pytest.approx(0.2)
