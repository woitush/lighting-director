import json
import queue
from pathlib import Path
import threading
import urllib.request

import numpy as np
import pytest
import soundfile as sf

from lightshow.beats import COBS, strike, strobe_pulse
from lightshow.effects import PARS, FixtureState
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.live import Live, make_live_server
from lightshow.show import Item, Show
from lightshow.vdj_accents import accent_targets
from lightshow.vdj_follow import Follower
from lightshow.vdj_midi import EFFECTIVE_STEM_BASES, STEM_CONTROLS, Deck
from lightshow.visual_cues import accents
from lightshow.waveform import load_or_read_wave


BEATS = {"kick": [[4.13, .8]], "clap": [[4.21, .78]], "hat": [], "stop": []}


def test_off_grid_and_manual_cues_have_stable_positions(rig, cal):
    song = Show({"path": "Test.wav", "beats": BEATS}, Grid(120, 0), [
        Item("reczne", "hit", 4.17, 4.18, {"fixtures": ["head_1"]}),
    ])
    live = Live(song, rig, cal)
    live.transport.set(song.grid.seconds_at(4.10), True, 10.0)
    first = json.loads(live.event(10, None))["visual"]
    live.transport.set(song.grid.seconds_at(4.12), True, 10.01)
    second = json.loads(live.event(10.01, None))["visual"]
    expected = [4.13, 4.17, 4.21]
    assert [a["bar"] for a in first["accents"]] == expected
    assert first["accents"] == second["accents"]
    assert first["accent_source"] == second["accent_source"]
    assert [a["kind"] for a in first["accents"]] == ["kick", "manual", "clap"]
    live.transport.set(song.grid.seconds_at(4.12), False, 10.02)
    assert json.loads(live.event(10.02, None))["visual"]["accents"] == []


def test_programmed_darkness_is_explicit_in_stream(rig, cal):
    song = Show({"path": "Test.wav"}, Grid(120, 0), [Item("reczne", "blackout", 4, 5)])
    live = Live(song, rig, cal)
    live.subscribers[queue.Queue(maxsize=1)] = True
    for bar, expected in [(3.9, False), (4.4, True), (5.1, False)]:
        live.transport.set(song.grid.seconds_at(bar), True, 10.0)
        live.frames(10.0)
        assert json.loads(live.event(10.0, None))["visual"]["stage_dark"] is expected


def test_manual_tv_cue_keeps_its_time_when_other_deck_drives_the_rhythm():
    authored = Show({}, Grid(120, 0), [Item("reczne", "hit", 8.15, 8.2)])
    heard = Show({"beats": BEATS}, Grid(100, 0), [])
    cue = accents(heard, 4.12, 100, manual=(authored, 8.1, 120))
    assert [a["bar"] for a in cue] == [4.13, 4.1616667, 4.21]


def test_filter_changes_only_automatic_accent_contribution():
    track = {"sense": 1.0, "beats": BEATS}
    room = {key: FixtureState(intensity=.1) for key in PARS}
    filtered = {key: FixtureState(intensity=.1) for key in PARS}
    strike(track, room, 4.13, 2)
    strike(track, filtered, 4.13, 2, accent_gain={"kick": 0})
    assert max(state.intensity for state in room.values()) > .3
    assert all(state.intensity == .1 for state in filtered.values())


@pytest.mark.parametrize(("bands", "expected"), [
    ({}, {"kick": 1, "clap": 1, "hat": 1}),
    ({"freq_mid": 0.0, "freq_high": .5}, {"kick": 1, "clap": 0, "hat": 1}),
    ({"freq_mid": .5, "freq_high": 0.0}, {"kick": 1, "clap": 0, "hat": 0}),
    ({"freq_low": 0.0, "freq_mid": .5}, {"kick": 0, "clap": 1, "hat": 1}),
])
def test_frequency_eq_is_independent_of_the_controller_knob_assignment(bands, expected):
    song = Deck(mixer={"eq_high": 0.0, "eq_mid": 0.0} | bands)
    assert accent_targets(song) == (1.0, expected)


def test_acapella_keeps_its_palette_but_has_no_percussion(rig, cal):
    grid = Grid(120, 0)
    song = Show({"path": "A.wav", "sense": 1.0, "beats": BEATS}, grid, [
        Item("auto", "palette", 1, 16, {"par_colors": ["#204ae0"] * len(PARS), "target": "pars", "par_level": .25}),
    ])
    live = Live(song, rig, cal)
    live.follower = Follower("A.wav")
    feed = live.follower.feed
    a, b = feed.decks.values()
    a.path, b.path = "A.wav", "B.wav"
    a.extended_stems_ready = b.extended_stems_ready = True
    for deck, heard in ((1, {"vocal"}), (2, {"kick", "hihat", "rhythm"})):
        for offset, stem in enumerate(STEM_CONTROLS):
            feed.short(0xB0, EFFECTIVE_STEM_BASES[deck] + offset, 64 if stem in heard else 0, 0)
    live._deck_beat_gains(0)
    live._deck_beat_gains(.1)
    assert 0 < live._accent_gains[1]["kick"] < 1
    live._deck_beat_gains(2)
    gains = live._accent_gains[1]
    assert gains == pytest.approx({"kick": 0, "clap": 0, "hat": 0}, abs=.001)
    assert live._accent_gains[2] == {"kick": 1, "clap": 1, "hat": 1}
    assert not strobe_pulse(song.track, 4.13, 2, gains=gains)
    assert strobe_pulse(song.track, 4.13, 2, gains=live._accent_gains[2])
    time = grid.seconds_at(4.13)
    silent_beat = render(song, rig, time, mix={"accent_gain": dict.fromkeys(gains, 0.0)})
    assert silent_beat == render(song, rig, time, mix={"beat_accents": False})
    assert any(s.intensity > 0 for s in silent_beat.values())
    assert silent_beat != render(song, rig, time)


def test_mid_cut_attenuates_measured_clap_but_preserves_authored_strobe(rig):
    grid = Grid(120, 0)
    beats = {"kick": [], "clap": [[4.13, .8]], "hat": [], "stop": []}
    song = Show({"path": "A.wav", "beats": beats, "sense": 1.0}, grid, [])
    gain = {"accent_gain": {"clap": 0}}
    t = grid.seconds_at(4.14)
    assert render(song, rig, t)[COBS[0]].intensity > 0
    assert render(song, rig, t, mix=gain)[COBS[0]].intensity == 0
    strobe = {"fixtures": [COBS[0]], "timing": "music", "level": .7}
    song.items = [Item("auto", "strobe", 4, 5, strobe)]
    assert render(song, rig, t, mix=gain)[COBS[0]].intensity == 0
    song.items = [Item("reczne", "strobe", 4, 5, strobe)]
    assert render(song, rig, t, mix=gain)[COBS[0]].intensity > 0


def test_waveform_reports_real_counts_and_cache_reuses_result(tmp_path):
    path = tmp_path / "synthetic.wav"
    sf.write(path, np.zeros(48000, dtype=np.float32), 24000)
    progress = []
    picture = load_or_read_wave(tmp_path, str(path), lambda *args: progress.append(args))
    assert picture["n"] == 300
    assert ("decode", 48000, 48000) in progress
    assert ("bands", 300, 300) in progress
    assert progress[-1] == ("finalize", None, None)
    assert load_or_read_wave(tmp_path, str(path), lambda *args: progress.append(args)) == picture
    assert len(progress) == 3


def test_demo_audio_is_served_locally_with_range(rig, cal, tmp_path, monkeypatch):
    from lightshow import live as module
    demo = Path(tmp_path) / "demo.wav"
    sf.write(demo, np.zeros(1200), 24000)
    monkeypatch.setattr(module, "EDITOR_DEMO", demo)
    live = Live(Show({"path": "Test.wav"}, Grid(120, 0), []), rig, cal)
    server = make_live_server(live, port=0)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/editor/demo-audio",
                                         headers={"Range": "bytes=0-43"})
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.headers["Content-Type"] == "audio/wav"
            assert response.status == 206 and response.read().startswith(b"RIFF")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
