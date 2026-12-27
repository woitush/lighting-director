"""The automation hears the track: what it finds in the sound, and what it may do with it."""
import base64
import copy
import json

import numpy as np
import pytest

from lightshow import beats, flicker
from lightshow.effects import HEADS, PARS
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.rig import Rig
from lightshow.show import Item, Show, load_show, save_show, validate

RATE = 150
LAMPS = (*PARS, "cob_1", "cob_2")
SECTIONS = [{"kind": k, "start_bar": a, "end_bar": b} for k, a, b in (("groove", 1, 9), ("break", 9, 17), ("drop", 17, 33))]


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


def wave(seconds, kicks=(), claps=(), quiet=()):
    """A track's sound picture: a steady bed with kicks (bass) and claps (middle and top) at these seconds."""
    n = int(seconds * RATE)
    rows = {"peak": np.full(n, 0.4), "low": np.full(n, 0.05), "mid": np.full(n, 0.05), "high": np.full(n, 0.05)}
    for times, names in ((kicks, ("low",)), (claps, ("mid", "high"))):
        for t in times:
            i = round(t * RATE)
            for name in names:
                tail = rows[name][i:i + 12]
                rows[name][i:i + 12] = np.maximum(tail, np.exp(-np.arange(len(tail)) / 5))
    for a, b in quiet:
        for row in rows.values():
            row[int(a * RATE):int(b * RATE)] = 0
    return {"rate": RATE, "n": n} | {k: base64.b64encode((np.sqrt(v) * 255).round().astype("uint8").tobytes()).decode() for k, v in rows.items()}


GRID = Grid(120.0, 0.0)                                        # a beat is half a second, a bar two


def made(kick=(), clap=(), hat=(), stop=()):
    return beats.Beats({"kick": [[b, 1.0] for b in kick], "clap": [[b, 1.0] for b in clap], "hat": [[b, 1.0] for b in hat], "stop": [list(s) for s in stop]})


def show(heard, sense, items=None, **track):
    base = [Item("auto", "palette", 1, 33, {"par_colors": ["#ff0000"] * 6, "head_colors": ["#0000ff"] * 4, "par_level": 0.6, "head_level": 0.5})]
    return Show({"path": "x.mp3", "style": "bigroom", "sections": copy.deepcopy(SECTIONS), "beats": heard} | ({"sense": sense} if sense is not None else {}) | track,
                GRID, base if items is None else items)


def test_it_hears_kicks_claps_and_silence_where_they_are():
    kicks, claps = [k * 0.5 for k in range(1, 60)], [k * 1.0 + 0.5 for k in range(0, 29)]
    got = beats.find(wave(32, kicks, claps, [(20.0, 20.4)]), GRID)
    at = [(b - 1) * 2 for b, _ in got["kick"]]
    alive = [k for k in kicks if not 19.95 < k < 20.45]
    assert len(at) == pytest.approx(len(alive), abs=2) and all(min(abs(t - k) for k in (*kicks, 20.4)) < 0.03 for t in at)
    assert len(got["clap"]) >= 26 and all(min(abs((b - 1) * 2 - c) for c in (*claps, 20.4)) < 0.03 for b, _ in got["clap"])
    assert len(got["stop"]) == 1 and got["stop"][0][0] == pytest.approx(11.0, abs=0.02) and got["stop"][0][1] == pytest.approx(11.2, abs=0.02)
    assert beats.problem(got) is None


def test_a_kick_is_a_short_push_and_the_pattern_keeps_its_colour(rig):
    s = show(made(kick=[1 + k / 4 for k in range(32)]), 1.0)
    on, after = render(s, rig, 4.01), render(s, rig, 4.30)
    assert on["par_rgb_a"].intensity > 0.7 > 0.2 > after["par_rgb_a"].intensity
    assert on["par_rgb_a"].color == (1.0, 0.0, 0.0)
    assert on["head_1"].intensity == after["head_1"].intensity == 0.5       # the heads are left alone
    soft = show(s.track["beats"], 0.3)
    assert render(soft, rig, 4.30)["par_rgb_a"].intensity > 0.3             # a low sense: gentler and longer


def test_a_clap_lights_the_cobs_for_a_tenth_of_a_second(rig):
    s = show(made(clap=[3.25]), 0.8)
    assert render(s, rig, 4.52)["cob_1"].intensity > 0.6
    assert render(s, rig, 4.75)["cob_1"].intensity < 0.1 and render(s, rig, 4.45)["cob_1"].intensity == 0


def test_off_means_exactly_as_before(rig):
    heard = made(kick=[1 + k / 4 for k in range(128)], clap=[1.25, 2.25], stop=[(3.0, 3.2)])
    plain = show(None, None); plain.track.pop("beats")
    for sense in (None, 0, 0.0):
        assert all(render(show(heard, sense), rig, t) == render(plain, rig, t) for t in (0.1, 4.05, 4.1, 33.0))


def test_the_break_is_left_calm_and_the_music_stopping_stops_the_light(rig):
    heard = made(kick=[1 + k / 4 for k in range(128)], stop=[(5.5, 5.75)])
    s = show(heard, 1.0)
    calm = {round(render(s, rig, GRID.seconds_at(9 + k / 40))["par_rgb_a"].intensity, 3) for k in range(1, 200)}
    assert calm == {0.6}
    dark = render(s, rig, GRID.seconds_at(5.6))
    assert all(dark[k].intensity == 0 for k in (*LAMPS, *HEADS))
    assert render(s, rig, GRID.seconds_at(17) - 0.05)["par_rgb_a"].intensity == 0        # a blink before the drop
    assert render(s, rig, GRID.seconds_at(17) - 0.4)["par_rgb_a"].intensity == 0.6


def test_the_owners_blocks_and_a_strobe_are_not_touched(rig):
    mine = Item("reczne", "hit", 2, 6, {"fixtures": list(LAMPS), "color": "#00ff00", "level": 0.33})
    strobe = Item("auto", "strobe", 6, 7, {"fixtures": list(PARS), "hz": 10.0, "color": "#ffffff"})
    heard = made(kick=[1 + k / 4 for k in range(32)], clap=[1.25 + k / 2 for k in range(16)])
    s = show(heard, 1.0)
    s.items += [mine, strobe]
    for k in range(80):
        f = render(s, rig, GRID.seconds_at(2 + k / 20.5))
        assert all(f[lamp].intensity == 0.33 for lamp in LAMPS)
    off = show(heard, 0); off.items += [mine, strobe]
    for k in range(40):
        t = GRID.seconds_at(6 + k / 41)
        assert [render(s, rig, t)[p].intensity for p in PARS] == [render(off, rig, t)[p].intensity for p in PARS]


@pytest.mark.parametrize("every", [1 / 4, 1 / 8, 1 / 16, 1 / 6])
def test_however_fast_the_music_the_room_never_flashes_like_a_strobe(rig, every):
    kicks = [1 + k * every for k in range(int(8 / every))]
    s = show(made(kick=kicks, clap=[k + every / 2 for k in kicks], hat=[1 + k / 16 for k in range(128)]), 1.0)
    bars = np.arange(1, 9, 0.005)
    room = np.array([np.mean([(f := render(s, rig, GRID.seconds_at(b)))[k].intensity for k in LAMPS]) for b in bars])
    gaps = flicker.flashes(bars, room)
    assert not flicker.runs(gaps, GRID.seconds_per_bar)
    assert len(gaps) / 16 <= flicker.CALM_PER_S + 0.1


def test_a_calm_style_leans_back_and_a_wild_one_forward():
    track = show(made(), 0.6, style="mój").track
    assert beats.sense_at(track | {"style": "spokojny"}, 2) < beats.sense_at(track, 2) < beats.sense_at(track | {"style": "ostry meksyk"}, 2)
    mixed = track | {"style_blocks": [{"style": "spokojny", "start_bar": 1, "end_bar": 5}]}
    assert beats.sense_at(mixed, 2) < beats.sense_at(mixed, 6) and beats.sense_at(track, 10) == 0


def test_the_show_file_keeps_them_and_checks_them(rig, tmp_path):
    s = show(made(kick=[1, 2], stop=[(2, 2.1)]), 0.5)
    assert validate(s, rig) == []
    save_show(s, tmp_path / "a.json")
    back = load_show(tmp_path / "a.json")
    assert back.track == s.track and copy.deepcopy(back.track)["beats"] is back.track["beats"]
    for change in ({"sense": 1.2}, {"sense": True}, {"beats": {"kick": [[1, 2]]}}, {"beats": made() | {"kick": [[2, 1], [1, 1]]}}, {"beats": made() | {"clap": [["a", 1]]}}):
        bad = show(made(), 0.5)
        bad.track |= change
        assert validate(bad, rig)


def test_listening_is_done_once_and_again_when_the_file_changes(tmp_path, monkeypatch):
    music = tmp_path / "utwór.wav"
    music.write_bytes(b"x" * 100)
    heard = []
    monkeypatch.setattr("lightshow.waveform.read_wave", lambda p: heard.append(p) or wave(20, [k / 2 for k in range(1, 38)]))
    folder = tmp_path / "analysis"
    assert beats.load(folder, str(music), GRID) is None and not heard      # never listens unless told to
    first = beats.load(folder, str(music), GRID, make=True)
    assert first["kick"] and beats.load(folder, str(music), GRID) == first and len(heard) == 1
    assert beats.load(folder, str(music), Grid(121.0, 0.0)) is None        # another beat grid: other bars
    music.write_bytes(b"x" * 101)
    assert beats.load(folder, str(music), GRID) is None
    (next(folder.glob("*.beats.json"))).write_text("{", encoding="utf-8")
    assert beats.load(folder, str(music), GRID, make=True) == first
    monkeypatch.setattr("lightshow.waveform.read_wave", lambda p: 1 / 0)
    assert beats.load(tmp_path / "x", str(music), GRID, make=True) is None


def test_the_marks_on_the_timeline_are_the_hits_that_play(rig):
    s = show(made(kick=[1 + k / 4 for k in range(128)], clap=[1.25]), 0.5)
    marks = beats.shown(s.track, GRID.seconds_per_bar)
    assert [1.25, "clap"] in marks and all(not 9 <= b < 17 for b, _ in marks) and {k for _, k in marks} == {"kick", "clap"}
    assert beats.shown(s.track | {"sense": 0}, GRID.seconds_per_bar) == []
