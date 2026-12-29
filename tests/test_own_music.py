"""Tempo heard from a file, and tracks from plain folders: found, corrected, never in VirtualDJ's way."""
import json
import os
import time
import wave

import numpy as np
import pytest

from lightshow import example, own_music, settings
from lightshow.grid import Grid
from lightshow.tempo import hear
from lightshow.vdj_db import Track, _norm, load_tracks

RATE = 44100


def song(path, bpm=126.0, first=0.4, seconds=40.0, hats=False):
    """Kicks on the beat, a new chord on every bar, louder every fourth bar."""
    t = np.arange(int(seconds * RATE)) / RATE
    out = np.zeros(t.size, "float32")
    k = np.arange(int(0.12 * RATE)) / RATE
    kick = np.sin(2 * np.pi * 55 * k) * np.exp(-25 * k)
    beat, n = 60 / bpm, 0
    while (at := first + n * beat) < seconds - 0.2:
        i = int(at * RATE)
        out[i:i + kick.size] += 0.8 * kick
        if hats:
            j = int((at + beat / 2) * RATE)
            noise = np.random.default_rng(n).normal(size=int(0.04 * RATE)) * np.exp(-60 * np.arange(int(0.04 * RATE)) / RATE)
            out[j:j + noise.size] += (0.35 * noise[:max(0, out.size - j)]).astype("float32")
        n += 1
    bar = np.floor((t - first) / (4 * beat)).astype(int)
    out += 0.15 * np.sin(2 * np.pi * np.array([220, 262, 196, 330])[bar % 4] * t) * (0.6 + 0.4 * (bar // 4 % 2))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1), file.setsampwidth(2), file.setframerate(RATE)
        file.writeframes((np.clip(out, -1, 1) * 30000).astype("<i2").tobytes())
    return str(path)


def off(a, b, period):
    r = (a - b) % period
    return min(r, period - r)


@pytest.mark.parametrize("bpm, first, hats", [(126.0, 0.4, False), (140.0, 1.1, True), (100.5, 0.2, True), (150.0, 0.0, False)])
def test_tempo_beat_and_bar_of_a_plain_song(tmp_path, bpm, first, hats):
    heard = hear(song(tmp_path / "a.wav", bpm, first, hats=hats))
    assert heard.bpm == pytest.approx(bpm, abs=0.1) and heard.steady
    assert off(heard.first_beat, first, 60 / bpm) < 0.035 and off(heard.first_beat, first, 240 / bpm) < 0.035


def test_very_quick_music_may_come_out_halved_and_that_is_what_the_button_is_for(tmp_path):
    assert hear(song(tmp_path / "a.wav", 174.0)).bpm == pytest.approx(87.0, abs=0.1)


def test_the_programs_own_sample_track():
    heard = hear(str(example.make(say=lambda _: None)))
    assert heard.bpm == pytest.approx(example.GRID.bpm, abs=0.05) and off(heard.first_beat, example.GRID.first_beat, 60 / example.GRID.bpm) < 0.035


def test_what_cannot_be_heard_says_why(tmp_path):
    (tmp_path / "zly.mp3").write_bytes(b"nie muzyka" * 100)
    with pytest.raises(ValueError, match="odczytać"):
        hear(str(tmp_path / "zly.mp3"))
    with pytest.raises(ValueError, match="słucham od"):
        hear(song(tmp_path / "krotki.wav", seconds=4))


def wait(music, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end and (music.left or not music.known):
        time.sleep(0.05)
    assert not music.left


def test_folders_are_listened_to_once_and_look_like_virtualdjs(tmp_path):
    a, b = song(tmp_path / "m" / "Artysta - Żółw.wav"), song(tmp_path / "m" / "głębiej" / "b.wav", 140.0)
    in_vdj = song(tmp_path / "m" / "znany.wav", 90.0)
    (tmp_path / "m" / "zly.mp3").write_bytes(b"x" * 5000)
    told = []
    music = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "m"], lambda: told.append(1), say=lambda _: None).start({_norm(in_vdj)})
    wait(music)
    assert set(music.tracks()) == {_norm(a), _norm(b)} and len(told) == 3
    assert {k: round(t.grid.bpm) for k, t in load_tracks(music.database).items()} == {_norm(a): 126, _norm(b): 140}
    from lightshow.vdj_library import load_library
    assert {r["title"] for r in load_library([music.database])} == {"Żółw", "b"}
    again = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "m"], say=lambda _: None)
    assert again._todo({_norm(in_vdj)}) == []                                  # also the broken one is not tried again
    song(tmp_path / "m" / "głębiej" / "b.wav", 120.0, seconds=41)
    assert again._todo({_norm(in_vdj)}) == [b]


def test_corrections_stay(tmp_path):
    a = song(tmp_path / "m" / "a.wav")
    music = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "m"], say=lambda _: None).start(); wait(music)
    was = music.tracks()[_norm(a)].grid
    beat = 60 / was.bpm
    assert music.fix(a, "half").first_beat == pytest.approx((was.first_beat + beat / 2) % (4 * beat), abs=1e-3)
    assert music.fix(a, "half").first_beat == pytest.approx((was.first_beat + beat) % (4 * beat), abs=1e-3)
    assert music.fix(a, "halve").bpm == was.bpm / 2 and music.fix(a, "double").bpm == was.bpm
    kept = own_music.OwnMusic(tmp_path / "dane", [])
    assert kept.tracks()[_norm(a)].grid == music.tracks()[_norm(a)].grid and kept.about(a) == {"steady": True, "sure": True}
    for path, how in ((a, "inaczej"), (a + "x", "half")):
        with pytest.raises(ValueError):
            music.fix(path, how)
    os.remove(a)
    assert kept.tracks() == {}


def test_virtualdjs_grid_wins_and_a_corrected_show_follows(tmp_path):
    from lightshow.analysis import track_slug
    from lightshow.autoloops import load_bank
    from lightshow.live import Live
    from lightshow.rig import Rig
    from lightshow.generate import generate
    from lightshow.show import load_show, save_show
    a, b = song(tmp_path / "m" / "a.wav"), song(tmp_path / "m" / "b.wav", 140.0)
    rig = Rig.load(); bank = load_bank(rig)
    live = Live(example.show(rig, bank), rig, rig.cal, autoloops=bank)
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    live.from_vdj = {_norm(b): Track(Grid(bpm=70.0, first_beat=0.1), 40.0, [], b)}
    live.music = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "m"], live.take_music, say=lambda _: None).start(); wait(live.music)
    assert live.tracks[_norm(b)].grid.bpm == 70.0 and live.tracks[_norm(a)].grid.bpm == pytest.approx(126, abs=0.1)
    was = live.tracks[_norm(a)].grid
    saved = live.shows_dir / f"{track_slug(a)}.json"
    save_show(generate(a, example.sections()[:2], was, rig, bank, "bigroom"), saved)
    before = load_show(saved)
    live.fix_grid(a, "beat")
    after = load_show(saved)
    assert after.grid.first_beat == live.tracks[_norm(a)].grid.first_beat == pytest.approx((was.first_beat + 60 / was.bpm) % (240 / was.bpm), abs=1e-3)
    assert after.items == before.items
    with pytest.raises(ValueError, match="zapisany pokaz"):
        live.fix_grid(a, "double")


def test_the_buttons_through_the_real_server(tmp_path):
    """Asked over the network with the lights running: an answer, not a deadlock."""
    import threading
    import urllib.error
    import urllib.request
    from lightshow.autoloops import load_bank
    from lightshow.live import Live, make_live_server
    from lightshow.rig import Rig
    a = song(tmp_path / "m" / "a.wav")
    rig = Rig.load(); bank = load_bank(rig)
    live = Live(example.show(rig, bank), rig, rig.cal, autoloops=bank)
    live.shows_dir, live.analysis_dir, live.from_vdj = tmp_path / "shows", tmp_path / "analysis", {}
    live.music = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "m"], live.take_music, say=lambda _: None).start(); wait(live.music)
    server = make_live_server(live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def post(fix, path=a):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}/editor/grid", json.dumps({"path": path, "fix": fix}).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status
        except urllib.error.HTTPError as error:
            return error.code
    try:
        was = live.tracks[_norm(a)].grid.first_beat
        assert post("beat") == 200 and live.tracks[_norm(a)].grid.first_beat != was
        assert live.lock.acquire(timeout=5); live.lock.release()                      # the lights can go on
        assert post("inaczej") == 400 and post("half") == 200
    finally:
        server.shutdown(); server.server_close(); live.stop()


def test_the_folders_in_the_settings():
    from conftest import EXAMPLE
    assert settings.check(dict(EXAMPLE))["music"] == {"folders": []}
    assert settings.check(EXAMPLE | {"music": {"folders": ["D:\\Muzyka"]}})["music"]["folders"] == ["D:\\Muzyka"]
    with pytest.raises(settings.SettingsError, match="music.folders"):
        settings.check(EXAMPLE | {"music": {"folders": "D:\\Muzyka"}})


def test_scan_progress_can_be_reported_on_a_legacy_windows_stream(monkeypatch):
    import io
    import sys

    raw = io.BytesIO()
    with io.TextIOWrapper(raw, encoding="cp1252", newline="\n", write_through=True) as output:
        monkeypatch.setattr(sys, "stdout", output)
        own_music._announce("Słucham muzyki")
        assert raw.getvalue() == b"S?ucham muzyki\n"


def test_add_a_folder_without_restarting_the_editor(tmp_path, monkeypatch, rig):
    import threading
    import urllib.error
    import urllib.request
    from lightshow import folder_picker, live as module
    from lightshow.autoloops import load_bank
    from lightshow.live import Live, make_live_server
    from conftest import EXAMPLE

    data = tmp_path / "dane"
    data.mkdir()
    music = tmp_path / "Moja muzyka żółta"
    a = song(music / "podfolder" / "Artysta - Próba.wav")
    b = song(music / "VirtualDJ.wav", 120)
    original = EXAMPLE | {"virtualdj": {"databases": ["D:\\VirtualDJ\\database.xml"], "midi_port": "Test"}}
    settings_file = data / "ustawienia.json"
    settings_file.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(settings, "FILE", settings_file)
    monkeypatch.setattr(module, "OUT", data)
    bank = load_bank(rig)
    live = Live(example.show(rig, bank), rig, rig.cal, autoloops=bank)
    live.from_vdj = live.tracks = {_norm(b): Track(Grid(bpm=70, first_beat=0.1), 40.0, [], b)}
    server = make_live_server(live, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/editor/library"

    def post(body, content_type="application/json"):
        request = urllib.request.Request(url + "/music", json.dumps(body).encode(), {"Content-Type": content_type})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status, json.load(reply)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    try:
        monkeypatch.setattr(folder_picker, "pick", lambda: "")
        assert post({"pick": True}) == (200, {"ok": True, "cancelled": True})
        assert json.loads(settings_file.read_text()) == original
        assert post({"pick": True}, "text/plain")[0] == 415
        assert post({"folder": "relative"})[0] == 400
        assert post({"folder": str(tmp_path / "missing")})[0] == 404
        assert post({"folder": a})[0] == 400
        monkeypatch.setattr(folder_picker, "pick", lambda: str(music))
        assert post({"pick": True}) == (200, {"ok": True, "folder": str(music), "added": True})
        assert post({"folder": str(music) + os.sep})[1]["added"] is False
        wait(live.music)
        with urllib.request.urlopen(url, timeout=10) as reply:
            assert any(row["path"] == a and row["has_grid"] for row in json.load(reply)["tracks"])
        assert live.tracks[_norm(b)].grid.bpm == 70
        assert live.tracks[_norm(a)].grid.bpm == pytest.approx(126, abs=0.1)
        assert json.loads(settings_file.read_text(encoding="utf-8")) == original | {"music": {"folders": [str(music)]}}
        live.local_addresses = ()
        assert post({"folder": str(music)})[0] == 403
    finally:
        if live.music:
            live.music.stop()
        server.shutdown(); server.server_close(); live.stop()


def test_adding_a_second_folder_during_analysis_queues_another_scan(tmp_path, monkeypatch):
    import threading

    music = own_music.OwnMusic(tmp_path / "dane", [tmp_path / "pierwszy"])
    entered, finish = threading.Event(), threading.Event()
    scans = []

    def scan(elsewhere):
        scans.append(tuple(music.folders))
        if len(scans) == 1:
            entered.set()
            assert finish.wait(5)

    monkeypatch.setattr(music, "_work", scan)
    music.start()
    try:
        assert entered.wait(5)
        music.add_folder(tmp_path / "drugi")
        assert music.status()["scanning"] and len(scans) == 1
        finish.set()
        end = time.monotonic() + 5
        while music.status()["scanning"] and time.monotonic() < end:
            time.sleep(0.01)
        assert scans == [(str(tmp_path / "pierwszy"),), (str(tmp_path / "pierwszy"), str(tmp_path / "drugi"))]
        assert not music.status()["scanning"]
    finally:
        finish.set()
        music.stop()
