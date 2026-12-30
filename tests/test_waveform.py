"""The detailed sound picture of the timeline: bands land where the sound is, saved and reused."""

import base64
import json

import numpy as np
import soundfile as sf

from lightshow import waveform


def _rows(wave):
    return {k: np.frombuffer(base64.b64decode(wave[k]), dtype="uint8") for k in ("peak", "low", "mid", "high")}


def _write(path, parts, sr=44100):
    sig = np.concatenate([a * np.sin(2 * np.pi * hz * np.arange(int(sec * sr)) / sr) for hz, sec, a in parts])
    sf.write(str(path), np.stack([sig, sig], axis=1).astype("float32"), sr)


def test_bass_then_hats_then_silence(tmp_path):
    f = tmp_path / "t.wav"
    _write(f, [(60, 1.0, 0.8), (6000, 1.0, 0.5), (60, 1.0, 0.0)])
    w = waveform.read_wave(str(f))
    assert w["rate"] == waveform.RATE and w["n"] == 3 * waveform.RATE
    r = _rows(w)
    assert all(len(v) == w["n"] for v in r.values())
    a, b, c = slice(20, 130), slice(170, 280), slice(320, 430)     # away from the joins
    assert r["low"][a].mean() > 200 and r["low"][b].mean() < 40
    assert r["high"][b].mean() > 200 and r["high"][a].mean() < 40
    assert r["peak"][a].mean() > 200 and r["peak"][c].max() == 0 and r["low"][c].max() < 10


def test_display_bands_keep_the_relative_levels_of_simultaneous_tones(tmp_path):
    sr = 44100
    at = np.arange(sr * 2) / sr
    def tone(bin_number):
        return np.sin(2 * np.pi * bin_number * sr / waveform.WINDOW * at)

    signal = 0.6 * tone(4) + 0.15 * tone(44) + 0.03 * tone(240)
    path = tmp_path / "mixed.wav"
    sf.write(path, signal, sr, subtype="FLOAT")
    wave = waveform.read_wave(str(path))
    display = wave["display"]
    assert display["version"] == waveform.DISPLAY_VERSION
    rows = {name: np.frombuffer(base64.b64decode(display[name]), dtype="uint8") for name in ("low", "mid", "high")}
    assert all(len(row) == wave["n"] for row in rows.values())
    low, mid, high = (row[20:-20].mean() for row in rows.values())
    np.testing.assert_allclose([mid / low, high / low], [0.25, 0.05], atol=0.005)
    legacy = _rows(wave)
    assert all(legacy[name][20:-20].mean() > 250 for name in rows)


def test_display_transient_above_the_ceiling_keeps_the_band_proportions():
    bands = np.ones((3, 1000))
    bands[:, 0] = [8, 4, 2]
    bands[:, 1] = 0
    display = waveform._display(bands)
    transient = [base64.b64decode(display[name])[0] for name in ("low", "mid", "high")]
    np.testing.assert_allclose(np.array(transient) / transient[0], [1, 0.5, 0.25], atol=0.005)
    assert all(base64.b64decode(display[name])[1] == 0 for name in ("low", "mid", "high"))


def test_display_keeps_the_relative_height_of_isolated_hits_in_silence():
    bands = np.zeros((3, 1000))
    bands[0, :2] = [8, 2]
    display = waveform._display(bands)
    assert base64.b64decode(display["low"])[:3] == bytes([255, 64, 0])


def test_empty_wave_is_silent_with_matching_rows(tmp_path):
    path = tmp_path / "empty.wav"
    with sf.SoundFile(path, mode="w", samplerate=44100, channels=1):
        pass
    wave = waveform.read_wave(str(path))
    assert wave["n"] == 1
    assert np.all(_rows(wave)["peak"] == 0)
    assert all(base64.b64decode(wave["display"][name]) == b"\x00" for name in ("low", "mid", "high"))


def test_saved_and_reused_until_the_file_changes(tmp_path, monkeypatch):
    f = tmp_path / "t.wav"
    _write(f, [(60, 1.0, 0.8)])
    first = waveform.load_or_read_wave(tmp_path / "analysis", str(f))
    assert first and list((tmp_path / "analysis").glob("*.wave.json"))
    calls = []
    monkeypatch.setattr(waveform, "read_wave", lambda p: calls.append(p) or {"n": 0})
    assert waveform.load_or_read_wave(tmp_path / "analysis", str(f)) == first and not calls
    _write(f, [(60, 2.0, 0.8)])                                    # a different file: read again
    waveform.load_or_read_wave(tmp_path / "analysis", str(f))
    assert calls


def test_old_wave_cache_is_enriched_without_invalidating_beat_stamp(tmp_path):
    path = tmp_path / "old.wav"
    _write(path, [(80, 1.0, 0.8)])
    original = waveform.read_wave(str(path))
    legacy = {key: value for key, value in original.items() if key != "display"}
    stamp = waveform._stamp(str(path))
    cache = waveform._cache(tmp_path, str(path))
    cache.write_text(json.dumps({"wave": legacy, "stamp": stamp}), encoding="utf-8")
    assert waveform.load_or_read_wave(tmp_path, str(path)) == original
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["stamp"] == stamp
    assert saved["wave"]["display"] == original["display"]


def test_missing_or_broken_file_gives_none(tmp_path):
    assert waveform.load_or_read_wave(tmp_path, str(tmp_path / "nie-ma.mp3")) is None
    bad = tmp_path / "zly.mp3"
    bad.write_bytes(b"to nie jest dzwiek")
    assert waveform.load_or_read_wave(tmp_path, str(bad)) is None
