"""The detailed sound picture of the timeline: bands land where the sound is, saved and reused."""

import base64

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


def test_missing_or_broken_file_gives_none(tmp_path):
    assert waveform.load_or_read_wave(tmp_path, str(tmp_path / "nie-ma.mp3")) is None
    bad = tmp_path / "zly.mp3"
    bad.write_bytes(b"to nie jest dzwiek")
    assert waveform.load_or_read_wave(tmp_path, str(bad)) is None
