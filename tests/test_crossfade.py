"""Two decks at once: who leads, how much of each show is seen, and what never doubles up."""
import json
import re
import time
from pathlib import Path

import pytest

from conftest import MOVE
from lightshow.autoloops_bank import autoloop_bank
from lightshow.crossfade import Pour, pour_home
from lightshow.effects import FixtureState
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show
from lightshow.vdj_follow import Follower, connect
from lightshow.vdj_midi import EFFECTIVE_STEM_BASES, EXTENDED_MIXER_BASES, EXTENDED_READY_OFFSET, STEM_CONTROLS

A, B = r"H:\Pierwszy.mp3", r"H:\Drugi.mp3"
BPM = 120.0                                              # a bar is 2 s, a phrase of 8 bars 16 s
RED, BLUE = "#ff0000", "#0000ff"


def look(path, hexcolor, *more, level=1.0):
    items = [Item("auto", "palette", 1.0, 500.0, {"par_colors": [hexcolor] * 6, "par_level": level,
                                                   "head_colors": [hexcolor] * 4, "head_level": level}), *more]
    return Show(track={"path": path}, grid=Grid(bpm=BPM, first_beat=0.0), items=items)


class Mix:
    """Two decks sending what VirtualDJ sends, 20 times a second."""

    def __init__(self, a=None, b=None, faders=True):
        rig = Rig.load()
        self.t = 100.0
        self.live = Live(load_show(MOVE), rig, rig.cal, code="1234", autoloops=autoloop_bank(), clock=lambda: self.t)
        self.live.track_shows = {A: a or look(A, RED), B: b or look(B, BLUE)}
        self.f = Follower(self.live.show.track["path"])
        self.short, self.sysex = connect(self.live, self.f)
        self.at, self.playing, self.faders, self.last = {}, {}, faders, None

    def deck(self, n, path, seconds, fader=1.0):
        self.sysex(bytes([0xF0, 0x7D, n]) + path.ljust(120).encode("ascii") + b"\xF7", self.t)
        self.at[n], self.playing[n] = seconds, True
        self.short(0x90, 0x10 * n, 127, self.t)
        self.fader(n, fader)

    def fader(self, n, level):
        if self.faders:
            self.short(0xB0, 0x10 * n + 9, round(level * 127), self.t)
        self.short(0x90, 0x10 * n + 1, 127 if level > 0 else 0, self.t)

    def cross(self, x):
        self.short(0xB0, 0x30, round(x * 127), self.t)

    def run(self, seconds, each=None):
        for _ in range(round(seconds * 20)):
            self.t += 0.05
            for n in self.at:
                if self.playing[n]:
                    self.at[n] += 0.05
                    ms = round(self.at[n] * 1000)
                    for i in (2, 1, 0):
                        self.short(0xB0, 0x10 * n + i, (ms >> (7 * i)) & 0x7F, self.t)
            self.last = self.frame()
            if each:
                each(self)

    def frame(self):
        seen = {}
        real = self.live._finish
        self.live._finish = lambda base, *a, **k: (seen.update(base), real(base, *a, **k))[1]
        try:
            self.live.frames(self.t)
        finally:
            self.live._finish = real
        return seen

    def par(self):
        s = self.last["par_rgb_a"]
        return tuple(round(s.intensity * c, 2) for c in s.color)


@pytest.mark.parametrize("old,new", [(1, 2), (2, 1)])
def test_an_even_mix_shows_both_and_the_newer_track_leads_from_its_phrase(old, new):
    m = Mix()
    m.deck(old, A, 60.0)
    m.run(1)
    m.deck(new, B, 10.0)                                 # its next phrase starts at 16 s
    m.run(5)
    assert m.f.lead == old and m.par() == pytest.approx((0.5, 0, 0.5), abs=0.02)
    m.run(2)
    assert m.f.lead == new and m.f.path == B
    assert m.live.transport.position(m.t) == pytest.approx(m.at[new], abs=0.06)
    assert m.par() == pytest.approx((0.5, 0, 0.5), abs=0.02)      # the change of the lead is not seen in the colours
    m.run(40)
    assert m.f.lead == new                               # and it does not go back and forth
    m.fader(old, 0)
    m.run(1)
    assert m.par() == pytest.approx((0, 0, 1), abs=0.01)


def test_channel_faders_pour_one_show_into_the_other():
    m = Mix()
    m.deck(1, A, 60.0)
    m.run(1)
    assert m.par() == (1, 0, 0)
    m.deck(2, B, 1.0, fader=0.25)
    m.run(1)
    assert m.f.lead == 1 and m.par() == pytest.approx((0.8, 0, 0.2), abs=0.02)


def test_beat_deck_drives_timed_visuals_while_acapella_keeps_its_color():
    a, b = look(A, RED, level=.2), look(B, BLUE, level=.2)
    for show, onset in ((a, 2.92), (b, 3.14)):
        show.track.update(sense=1.0, beats={"kick": [[onset, .85]], "clap": [], "hat": [], "stop": []})
    m = Mix(a, b)
    m.cross(.5)
    m.deck(1, A, 3.5)
    m.run(.1)
    m.deck(2, B, 3.5)
    for deck, heard in ((1, {"vocal"}), (2, {"kick", "hihat", "rhythm"})):
        m.short(0xB0, EXTENDED_MIXER_BASES[deck] + EXTENDED_READY_OFFSET, 127, m.t)
        for offset, stem in enumerate(STEM_CONTROLS):
            m.short(0xB0, EFFECTIVE_STEM_BASES[deck] + offset, 64 if stem in heard else 0, m.t)
    m.run(.7)
    status = json.loads(m.live.event(m.t, None))
    assert m.f.lead == 1 and m.f.seen(1) == pytest.approx(.5)
    assert status["rhythm"]["deck"] == 2
    assert status["rhythm"]["telemetry"]["1"]["stem_mix"] == "acap"
    assert status["rhythm"]["telemetry"]["2"]["stem_mix"] == "beat"
    assert status["visual"]["accents"][0]["bar"] == 3.14
    assert m.par()[0] > 0 and m.par()[2] > 0


def test_the_crossfader_counts_as_well():
    m = Mix()
    m.cross(0.0)
    m.deck(1, A, 60.0)
    m.deck(2, B, 1.0)
    m.f.feed.decks[2].audible = False
    m.run(1)
    assert m.par() == (1, 0, 0)
    m.f.feed.decks[2].audible = True
    m.cross(0.5)
    m.run(1)
    assert m.par() == pytest.approx((0.5, 0, 0.5), abs=0.02) and m.f.lead == 1
    m.cross(0.95)                                        # drowns the first one: no waiting for a phrase, only for a bar
    m.run(2.1)
    assert m.f.lead == 2


def test_one_quiet_deck_alone_is_not_dimmed():
    m = Mix()
    m.deck(1, A, 60.0, fader=0.2)
    m.run(1)
    assert m.par() == (1, 0, 0)


def test_the_older_track_takes_the_lead_back_only_when_clearly_louder():
    m = Mix()
    m.deck(1, A, 0.0)
    m.run(1)
    m.deck(2, B, 15.0)
    m.run(2)
    assert m.f.lead == 2
    m.fader(2, 0.8)
    m.run(20)
    assert m.f.lead == 2
    m.fader(2, 0.4)
    m.run(20)
    assert m.f.lead == 1


def test_stopping_the_leading_deck_hands_over_at_once():
    m = Mix()
    m.deck(1, A, 60.0)
    m.run(1)
    m.deck(2, B, 1.0, fader=0.5)
    m.run(1)
    m.short(0x90, 0x10, 0, m.t)
    m.playing[1] = False
    m.run(0.1)
    assert m.f.lead == 2 and m.live.transport.playing
    m.run(0.5)
    assert m.par() == pytest.approx((0, 0, 1), abs=0.01)


def test_a_looped_track_takes_over_without_reaching_its_phrase():
    m = Mix()
    m.deck(1, A, 60.0)
    m.run(1)
    m.deck(2, B, 2.0)

    def loop(m):
        if m.at[2] >= 6.0:
            m.at[2] -= 4.0
    m.run(15, loop)
    assert m.f.lead == 1
    m.run(9, loop)
    assert m.f.lead == 2


def test_without_faders_the_lights_go_over_by_themselves():
    m = Mix(faders=False)
    m.deck(1, A, 60.0)
    m.run(1)
    m.deck(2, B, 1.0)
    m.run(4)
    red, _, blue = m.par()
    assert 0.3 < blue < 0.7 and red + blue == pytest.approx(1, abs=0.02)
    m.run(6)
    assert m.par() == pytest.approx((0, 0, 1), abs=0.01)
    m.run(8)
    assert m.f.lead == 2


def test_a_slammed_crossfader_takes_a_moment():
    m = Mix()
    m.deck(1, A, 60.0)
    m.deck(2, B, 1.0)
    m.cross(0.05)
    m.run(1)
    m.cross(0.95)
    m.run(0.1)
    assert m.par()[0] > 0.5


def test_heads_strobes_and_lasers_come_from_one_show():
    spot = Item("auto", "spot", 1.0, 500.0, {"heads": ["head_1"], "target": "console", "level": 1.0, "color": BLUE})
    strobe = Item("auto", "strobe", 2.0, 3.0, {"fixtures": ["par_rgb_a", "par_rgb_b"], "hz": 10.0})
    laser = Item("auto", "laser", 1.0, 3.0, {"laser": "laser_1"})
    mine = Item("auto", "spot", 1.0, 500.0, {"heads": ["head_1"], "target": "left", "level": 1.0, "color": RED})
    m = Mix(look(A, RED, mine), look(B, BLUE, spot, strobe, laser))
    lasers = [k for k, f in m.live.rig.fixtures.items() if f.kind == "laser"]
    laser.params["laser"] = lasers[0]
    m.deck(1, A, 60.0)
    m.run(1)
    m.deck(2, B, 0.0)
    seen = []

    def look_at(m):
        if m.t > 101.6:
            seen.append(m.last["par_rgb_a"].intensity)
            head = m.last["head_1"]
            assert head.color == (1, 0, 0) and head.target == look_left
            assert m.last["par_rgb_a"].strobe_hz == 0 and m.last[lasers[0]].intensity == 0
    from lightshow.effects import named_target
    look_left = named_target(m.live.rig, "left", "head_1")
    m.run(4, look_at)
    steps = [abs(a - b) for a, b in zip(seen, seen[1:])]
    assert max(steps) < 0.12                             # the other show's strobe is no strobe here


def test_two_shows_strobes_keep_the_pause_between_them():
    a = Item("auto", "strobe", 31.0, 32.0, {"fixtures": ["par_rgb_a"], "hz": 10.0})
    b = Item("auto", "strobe", 9.0, 10.0, {"fixtures": ["par_rgb_a"], "hz": 10.0})
    m = Mix(look(A, RED, a), look(B, BLUE, b))
    times = {1: [], 2: []}
    m.deck(1, A, 58.0)                                   # A strobes at 60-62 s
    m.run(1)
    m.deck(2, B, 13.0)                                   # B takes over at 16 s, just after, and has its own right there

    m.run(8, lambda m: times[m.f.lead].append(m.last["par_rgb_a"].strobe_hz))
    assert m.f.lead == 2 and any(times[1]) and not any(times[2])


def test_a_track_without_a_show_leaves_the_leading_one_alone():
    m = Mix()
    m.live.track_shows[B] = None
    m.deck(1, A, 60.0)
    m.run(1)
    m.deck(2, B, 1.0, fader=0.4)
    m.run(2)
    assert m.par() == (1, 0, 0) and not m.live.autoloops.on


def test_autoloops_that_started_by_themselves_stop_for_a_track_with_a_show():
    m = Mix()
    m.live.track_shows[A] = None
    m.deck(1, A, 60.0)
    m.run(1)
    assert m.live.autoloops.on
    m.fader(1, 0)
    m.deck(2, B, 1.0)
    m.run(1)
    assert not m.live.autoloops.on and m.par() == (0, 0, 1)


def test_the_next_track_is_made_before_it_is_heard(monkeypatch):
    m = Mix()
    del m.live.track_shows[B]
    made = look(B, BLUE)
    monkeypatch.setattr(m.live, "_make_show", lambda path: made)
    m.deck(1, A, 60.0)
    m.deck(2, B, 0.0, fader=0)
    m.run(0.1)
    for _ in range(100):
        if B in m.live.track_shows:
            break
        time.sleep(0.01)
    assert m.live.track_shows[B] is made and m.par() == (1, 0, 0)


def test_wystep_hears_about_both_tracks():
    m = Mix()
    m.deck(1, A, 60.0)
    m.run(1)
    assert json.loads(m.live.event(m.t, None))["mixing"] is None
    m.deck(2, B, 1.0, fader=0.5)
    m.run(1)
    mixing = json.loads(m.live.event(m.t, None))["mixing"]
    assert mixing["faders"] and [(d["deck"], d["name"], d["lead"], d["show"]) for d in mixing["decks"]] == [
        (1, "Pierwszy.mp3", True, True), (2, "Drugi.mp3", False, True)]
    assert [d["share"] for d in mixing["decks"]] == pytest.approx([0.67, 0.33], abs=0.01)


def test_home_lamps_mix_their_own_parts_and_what_follows_the_stage():
    lead, other = {"a": (1.0, 0.0, 0.0), "b": (1.0, 0.0, 0.0)}, {"a": (0.0, 0.0, 1.0)}
    out = pour_home(lead, other, 0.5, {"b": (0.0, 1.0, 0.0), "c": (0.0, 0.0, 0.0)})
    assert out == {"a": (0.5, 0.0, 0.5), "b": (0.5, 0.5, 0.0)}
    assert pour_home(lead, {}, 0.5, {"a": None, "b": None}) == lead


def test_a_head_dark_in_the_leading_show_shows_the_other_ones_colour():
    rig, pour = Rig.load(), Pour()
    other = {k: FixtureState(1.0, (0.0, 0.0, 1.0), (1.0, 1.0, 0.0)) for k in rig.fixtures}
    lead = {k: FixtureState() for k in rig.fixtures}
    pour.soften("x", other, 0.0)
    pour.into(lead, other, 0.5, rig, 0.0)
    assert lead["head_1"] == FixtureState(0.5, (0.0, 0.0, 1.0), (1.0, 1.0, 0.0))
    assert all(lead[k].intensity == 0 for k, f in rig.fixtures.items() if f.kind in ("laser", "fog"))


def test_the_virtualdj_files_send_what_the_program_reads():
    here = Path(__file__).parents[1] / "vdj"
    device, mapper = (here / "Lightshow.xml").read_text("utf-8"), (here / "Lightshow_mapper.xml").read_text("utf-8")
    sent = {name: cc for cc, name in re.findall(r'<bar cc="(0x\w+)" min="0" max="127" name="(\w+)"', device)}
    assert {"FADER_1": "0x19", "FADER_2": "0x29", "CROSS": "0x30"}.items() <= sent.items()
    assert set(re.findall(r'name="(\w+)" (?:channel|/)', device)) | {"FILE_1", "FILE_2"} == set(re.findall(r'map value="(\w+)"', mapper))
