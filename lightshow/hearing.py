"""Step B2: what a listener hears besides bass and loudness: singing, melody, how bright and busy the sound is, the key.

Only numpy: a spectrum of the middle of the stereo picture, features that tell a voice from instruments (its pitch
glides between the semitones, it is in the middle, its sound changes syllable by syllable) and a small trained net
(`hearing_net.json`: its weights only). Values are per bar of the track's grid, 0..1.
"""

from __future__ import annotations

import math

RATE, SIZE, HOP = 22050, 2048, 512
FRAME_S = HOP / RATE
WINDOW, STRIDE = 43, 21      # frames in one window (1 s) and between windows (half a second)
OCTAVES, PER_OCTAVE, LOWEST = 5, 60, 160.0
SHIFTS = 5                   # a voice may move this many 1/60 octaves between two frames


def _mel(hz):
    import numpy as np
    return 2595 * np.log10(1 + np.asarray(hz) / 700)


def _mel_bank(count=40, low=100.0, high=9000.0):
    import numpy as np
    freqs = _mel(np.arange(SIZE // 2 + 1) * RATE / SIZE)
    edges = np.linspace(_mel(low), _mel(high), count + 2)
    up = (freqs[:, None] - edges[None, :-2]) / (edges[1:-1] - edges[:-2])
    down = (edges[None, 2:] - freqs[:, None]) / (edges[2:] - edges[1:-1])
    return np.maximum(0, np.minimum(up, down)).astype("float32")


def _log_bank():
    """Linear bins -> 1/60 octave steps, interpolated."""
    import numpy as np
    want = LOWEST * 2 ** (np.arange(OCTAVES * PER_OCTAVE) / PER_OCTAVE) * SIZE / RATE
    k = want.astype(int)
    bank = np.zeros((SIZE // 2 + 1, want.size), dtype="float32")
    bank[k, np.arange(want.size)] = 1 - (want - k)
    bank[k + 1, np.arange(want.size)] += want - k
    return bank


def read_stereo(path: str, start: float = 0.0, seconds: float | None = None):
    """(middle, side) at about 22 kHz and the exact rate."""
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        f.seek(min(f.frames, int(start * sr)))
        x = f.read(-1 if seconds is None else int(seconds * sr), dtype="float32", always_2d=True)
    left, right = x[:, 0], x[:, -1]
    q = max(1, round(sr / RATE))

    def down(v):
        if q > 1:                                            # a short low-pass, then every q-th sample
            taps = np.sinc(np.arange(-16, 17) * 0.9 / q) * np.hamming(33)
            v = np.convolve(v, (taps / taps.sum()).astype("float32"), "same")[::q]
        return v.astype("float32")
    return down((left + right) / 2), down((left - right) / 2), sr / q


def spectrum(signal):
    """Power, frames x bins."""
    import numpy as np
    if signal.size < SIZE:
        signal = np.pad(signal, (0, SIZE - signal.size))
    frames = np.lib.stride_tricks.sliding_window_view(signal, SIZE)[::HOP]
    window, out = np.hanning(SIZE).astype("float32"), []
    for k in range(0, len(frames), 2048):
        out.append((np.abs(np.fft.rfft(frames[k:k + 2048] * window, axis=1)) ** 2).astype("float32"))
    return np.concatenate(out)


def voice_features(mid, side):
    """One row for every half a second: what tells a voice from instruments."""
    import numpy as np
    bank = _mel_bank()
    mel, mel_side = mid @ bank, side @ bank
    top = float(np.percentile(mel.sum(1), 95)) + 1e-9         # the level of the file does not matter
    logs = np.log10(mel / top + 1e-6)
    n = np.arange(40)
    dct = np.cos(np.pi / 40 * (n + 0.5)[:, None] * np.arange(21)[None, :]).astype("float32")
    mfcc = logs @ dct / 40
    delta = np.zeros_like(mfcc)
    delta[2:-2] = mfcc[4:] - mfcc[:-4]
    groups = np.repeat(np.arange(8), 5)
    wide = np.stack([mel_side[:, groups == g].sum(1) / (mel[:, groups == g].sum(1) + mel_side[:, groups == g].sum(1) + 1e-9 * top) for g in range(8)], 1)

    fine = np.log10(mid @ _log_bank() / top + 1e-7)
    fine = fine - np.apply_along_axis(lambda r: np.convolve(r, np.ones(31) / 31, "same"), 1, fine)     # peaks only
    fine = np.maximum(0, fine).astype("float32")
    bins, bands = np.arange(OCTAVES * PER_OCTAVE), 6
    centres = np.linspace(PER_OCTAVE * 0.9, OCTAVES * PER_OCTAVE - PER_OCTAVE * 0.6, bands)
    tri = np.maximum(0, 1 - np.abs(bins[:, None] - centres[None, :]) / PER_OCTAVE).astype("float32")
    power = (fine ** 2) @ tri + 1e-6
    scores = []
    for s in range(-SHIFTS, SHIFTS + 1):
        moved = np.roll(fine[1:], -s, axis=1)
        scores.append((fine[:-1] * moved) @ tri / np.sqrt(power[:-1] * power[1:]))
    scores = np.stack(scores, 2)                             # frames x bands x shifts
    best = scores.argmax(2) - SHIFTS
    sure = scores.max(2)
    best, sure = np.concatenate([best, best[-1:]]), np.concatenate([sure, sure[-1:]])
    peaky = np.log10(power)

    rows = []
    for k in range(0, max(1, len(mfcc) - WINDOW + 1), STRIDE):
        w = slice(k, k + WINDOW)
        moving = np.abs(best[w]) * sure[w]
        rows.append(np.concatenate([
            mfcc[w].mean(0), mfcc[w].std(0), delta[w].std(0), wide[w].mean(0), wide[w].std(0),
            moving.mean(0), (best[w] != 0).mean(0), np.abs(np.diff(best[w], axis=0)).mean(0), sure[w].mean(0), sure[w].std(0),
            peaky[w].mean(0), peaky[w].std(0)]))
    return np.array(rows, dtype="float32")


# ---- from the features to what the bars sound like
VERSION = 1
SINGS = 0.5                  # a bar with at least this is singing
SURE = 0.8                   # a single bar counts only when it is this clear
TUNE = 0.3                   # less melody than this: nothing to recognise
SAME = 0.75


def _net():
    import json
    from functools import lru_cache
    from pathlib import Path
    import numpy as np

    @lru_cache(maxsize=1)
    def load():
        data = json.loads((Path(__file__).parent / "hearing_net.json").read_text(encoding="utf-8"))
        return {k: np.array(v, dtype="float32") for k, v in data.items()}
    global _net
    _net = load
    return load()


def voice(features):
    """How sure it is that somebody sings, 0..1 for every row of voice_features."""
    import numpy as np
    n = _net()
    hidden = np.maximum(0, (features - n["mean"]) / n["spread"] @ n["w1"] + n["b1"])
    return 1 / (1 + np.exp(-np.clip(hidden @ n["w2"] + n["b2"], -30, 30)))


def listen(mid, side, rate: float, grid) -> dict:
    """Per bar: `vocals`, `melody` (how much of the sound has a pitch), `moves` (does it change notes, or is it held),
    `highs` (hats and air); and the notes of every bar for finding the same music again."""
    import numpy as np
    power, power_side = spectrum(mid), spectrum(side)
    count = max(1, math.ceil(grid.bar_at(mid.size / rate) - 1e-6) - 1)
    edges = np.array([grid.seconds_at(1 + k / 4) for k in range(count * 4 + 1)])      # quarters of a bar
    sung = voice(voice_features(power, power_side))
    at = ((np.arange(len(sung)) * STRIDE + WINDOW / 2) * HOP + SIZE / 2) / rate
    slot = np.searchsorted(edges[::4], at, "right") - 1
    vocals = [float(sung[slot == b].mean()) if (slot == b).any() else 0.0 for b in range(count)]

    fine = np.sqrt(power @ _log_bank())
    smooth = np.apply_along_axis(lambda r: np.convolve(r, np.ones(31) / 31, "same"), 1, fine)
    peaks = np.maximum(0, fine - 1.5 * smooth)
    held = np.minimum(peaks[:-4], peaks[4:])                 # a note is still there 0.1 s later, a drum is not
    notes = np.arange(OCTAVES * PER_OCTAVE) // (PER_OCTAVE // 12) % 12
    chroma = np.stack([held[:, notes == n].sum(1) for n in range(12)], 1)
    root = round(12 * math.log2(LOWEST / 261.6256)) % 12     # the note of the lowest bin
    chroma = np.roll(chroma, root, axis=1)
    highs = np.sqrt(power[:, int(5000 * SIZE / RATE):].sum(1))
    times = (np.arange(len(chroma)) * HOP + SIZE / 2) / rate
    beat = np.searchsorted(edges, times, "right") - 1
    quarters, air = np.zeros((count * 4, 12)), np.zeros(count)
    for q in range(count * 4):
        if (beat == q).any():
            quarters[q] = chroma[beat == q].mean(0)
    for b in range(count):
        if (beat // 4 == b).any():
            air[b] = highs[:len(beat)][beat // 4 == b].mean()
    strength = quarters.sum(1)
    unit = quarters / (np.linalg.norm(quarters, axis=1, keepdims=True) + 1e-9)
    change = np.r_[0, 1 - (unit[1:] * unit[:-1]).sum(1)] * (strength > 0.1 * np.percentile(strength, 95))

    def level(v):
        top = float(np.percentile(v, 95))
        return [round(min(1.0, float(x) / top), 3) if top > 1e-6 else 0.0 for x in v]
    return {"vocals": [round(v, 3) for v in vocals], "melody": level(strength.reshape(-1, 4).mean(1)),
            "moves": [round(float(v), 3) for v in change.reshape(-1, 4).mean(1)], "highs": level(air),
            "notes": np.round(unit, 2).reshape(count, 48).tolist()}


def _file(folder, track):
    from pathlib import Path
    from .analysis import track_slug
    return Path(folder) / f"{track_slug(track.path)}.heard.json"


def load_heard(folder, track) -> dict | None:
    import json
    from .audio import _stamp
    try:
        data = json.loads(_file(folder, track).read_text(encoding="utf-8"))
        return data["heard"] if data.get("stamp") == _stamp(track) | {"heard": VERSION} else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def compute_heard(folder, track) -> dict | None:
    """What the track sounds like: from the saved file, else listen (about five seconds) and save. None: unreadable."""
    import json
    from .audio import MAX_SECONDS, _stamp
    if (known := load_heard(folder, track)) is not None:
        return known
    try:
        stamp = _stamp(track) | {"heard": VERSION}
        import soundfile as sf
        if sf.info(track.path).duration > MAX_SECONDS / 6:   # a whole recorded set: too much for the memory
            return None
        heard = listen(*read_stereo(track.path), track.grid)
    except Exception:                                        # missing file, unknown format, broken file
        return None
    target = _file(folder, track)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".tmp")
    part.write_text(json.dumps({"track": track.path, "stamp": stamp, "heard": heard}) + "\n", encoding="utf-8")
    part.replace(target)
    return heard


def singing(vocals: list[float]) -> list[list[int]]:
    """[first bar, first bar after] of every sung stretch; one bar of breath does not end it."""
    out: list[list[int]] = []
    for bar, v in enumerate(vocals, 1):
        if v >= SINGS:
            if out and bar - out[-1][1] <= 1:
                out[-1][1] = bar + 1
            else:
                out.append([bar, bar + 1])
    return [[a, b] for a, b in out if b - a > 1 or vocals[a - 1] >= SURE]


def mean(values: list[float], a: int, b: int) -> float:
    part = values[a - 1:b - 1]
    return sum(part) / len(part) if part else 0.0


def sounds(heard: dict, a: int, b: int, bass: float | None = None) -> list[str]:
    """A part of the track in plain words."""
    vocals, melody, moves = (mean(heard[k], a, b) for k in ("vocals", "melody", "moves"))
    share = sum(v >= SINGS for v in heard["vocals"][a - 1:b - 1]) / max(1, len(heard["vocals"][a - 1:b - 1]))
    out = ["singing" if share >= 0.5 else "some singing" if share >= 0.15 else "no singing"]
    if melody < 0.25:
        out.append("hardly any melody")
    else:
        typical = sorted(heard["moves"])[len(heard["moves"]) // 2]
        out.append(("strong " if melody > 0.6 else "soft ") + ("moving melody" if moves > typical else "held chords"))
    if bass is not None:
        out.append("full bass" if bass >= 0.65 else "no kick" if bass < 0.3 else "light bass")
    return out


def same_music(heard: dict, parts: list[tuple[int, int]]) -> list[int | None]:
    """For every part the index of the one before it that plays the same notes, bar for bar."""
    import numpy as np
    notes = np.array(heard["notes"], dtype="float32")
    if not len(notes):
        return [None] * len(parts)
    notes = notes - notes.mean(0)
    notes /= np.linalg.norm(notes, axis=1, keepdims=True) + 1e-6
    out: list[int | None] = []
    for n, (a, b) in enumerate(parts):
        found, best = None, SAME
        for m, (c, d) in enumerate(parts[:n]):
            size = min(b - a, d - c, len(notes) - a + 1)
            if size < 4 or min(mean(heard["melody"], a, b), mean(heard["melody"], c, d)) < TUNE:
                continue
            alike = float(np.median((notes[a - 1:a - 1 + size] * notes[c - 1:c - 1 + size]).sum(1)))
            if alike >= best:
                found, best = m, alike
        out.append(found)
    return out

