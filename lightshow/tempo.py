"""The tempo, the beat and the first bar of a track, heard from the file itself.

The method and most of the arithmetic are `lighting/songmap.py` of dj-lights, https://github.com/gatordevin/dj-lights,
Copyright (c) 2026 Devin Willis, MIT License (LICENSES/MIT-dj-lights.txt): spectral-flux onsets, an autocorrelation of
them, a search for the grid most onsets fall on, the kick to tell the beat from the off-beat, and changes of sound to
find the first beat of a bar. Changed: read with soundfile at any sample rate, one steady tempo only (all our program
knows), and it says when the tempo moves.

It is a guess, a good one for dance music. The owner can shift it by half a beat or a beat, halve it or double it.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

NFFT, HOP = 2048, 512
RATE = 22050                    # about: 44.1 and 48 kHz are both halved
LAG_FRAMES = 0.057 * 22050 / HOP     # from the attack to the peak of its onset; measured on 60 tracks against VirtualDJ
MIN_SECONDS, MAX_SECONDS = 8, 35 * 60


@dataclass
class Heard:
    bpm: float
    first_beat: float           # seconds: the first beat of a bar, within the first bar of the file
    length_s: float
    steady: bool                # False: the tempo moves, one grid cannot fit it all
    sure: float                 # how much better this first beat of the bar is than the next best; under 0.15 is a guess


def read(path: str):
    """(mono, its rate), decoded piece by piece so that a long file does not fill the memory twice."""
    import soundfile as sf
    with sf.SoundFile(path) as file:
        rate, step = file.samplerate, max(1, round(file.samplerate / RATE))
        if not MIN_SECONDS <= file.frames / rate <= MAX_SECONDS:
            raise ValueError(f"utwór ma {file.frames / rate:.0f} s: słucham od {MIN_SECONDS} s do {MAX_SECONDS // 60} minut")
        taps = np.sinc(np.arange(-16, 17) * 0.9 / step) * np.hamming(33) if step > 1 else np.ones(1)
        taps = (taps / taps.sum()).astype("float32")
        out, tail = [], np.zeros(0, "float32")
        for block in file.blocks(blocksize=step << 17, dtype="float32", always_2d=True):
            mono = np.concatenate([tail, block.mean(axis=1)]) if tail.size else block.mean(axis=1)
            tail = mono[-32:] if step > 1 else tail
            out.append(np.convolve(mono, taps, "same")[tail.size and mono.size - block.shape[0]:][::step] if step > 1 else mono)
    return np.concatenate(out).astype("float32"), rate / step


def _bands(x, rate):
    """Per frame: 40 bands from 30 Hz to 11 kHz, the twelve notes, and low / middle / high."""
    count = 1 + max(0, (len(x) - NFFT) // HOP)
    window, freqs = np.hanning(NFFT).astype("float32"), np.fft.rfftfreq(NFFT, 1 / rate)
    place = np.clip(np.searchsorted(np.geomspace(30, 11000, 41), freqs) - 1, -1, 39)
    note = np.where((freqs >= 100) & (freqs <= 2000), np.round(12 * np.log2(np.maximum(freqs, 1) / 440.0)).astype(int) % 12, -1)
    to_band, to_note = np.zeros((40, freqs.size), "float32"), np.zeros((12, freqs.size), "float32")
    to_band[place[place >= 0], np.nonzero(place >= 0)[0]] = 1
    to_note[note[note >= 0], np.nonzero(note >= 0)[0]] = 1
    to_part = np.stack([(freqs >= a) & (freqs < b) for a, b in ((30, 150), (150, 2500), (2500, 11000))]).astype("float32")
    bands, notes, parts = np.zeros((count, 40), "float32"), np.zeros((count, 12), "float32"), np.zeros((count, 3), "float32")
    for s in range(0, count, 2048):
        frames = np.arange(s, min(count, s + 2048))[:, None] * HOP + np.arange(NFFT)[None]
        size = np.abs(np.fft.rfft(x[frames] * window, axis=1)).astype("float32")
        power = size * size
        e = s + len(frames)
        bands[s:e], notes[s:e], parts[s:e] = size @ to_band.T, power @ to_note.T, power @ to_part.T
    return bands, notes, parts


def _onsets(bands, fps):
    """How much starts in each frame: in all bands, and in the low ones (the kick and the attack of the bass)."""
    loud = np.log1p(100 * bands / (bands.max() + 1e-9))
    rise = np.maximum(0, np.diff(loud, axis=0, prepend=loud[:1]))
    whole, punch = rise.sum(1), rise[:, :14].sum(1)
    second = int(fps)
    whole = np.maximum(0, whole - np.convolve(whole, np.ones(second) / second, "same"))
    return whole / (whole.std() + 1e-9), punch / (punch.std() + 1e-9)


def _tempo(onsets, fps, span):
    """Beats a minute, coarsely: where the onsets are most like themselves a beat, two and four later."""
    flat = onsets - onsets.mean()
    size = 1 << (2 * flat.size - 1).bit_length()
    alike = np.fft.irfft(np.abs(np.fft.rfft(flat, size)) ** 2, size)[:flat.size]
    alike = alike / (alike[0] + 1e-9)
    tries = np.arange(*span, 0.25)
    at = lambda lag: np.interp(lag, np.arange(alike.size), alike, right=0.0)
    lag = 60 * fps / tries
    score = at(lag) + 0.5 * at(2 * lag) + 0.25 * at(4 * lag) + 0.25 * at(lag / 2)
    return float(tries[int(np.argmax(score * np.exp(-0.5 * (np.log2(tries / 120.0) / 0.9) ** 2)))])


def _grid(onsets, bpm, fps):
    """The steady grid most onsets fall on, within 1.5 % of this tempo: (bpm, seconds of a beat)."""
    count = onsets.size
    t, best = np.arange(count) / fps, (-1.0, bpm, 0.0)
    for tried in np.linspace(bpm * 0.985, bpm * 1.015, 241):
        beat = 60.0 / tried
        heap = np.bincount(np.minimum(((t % beat) / beat * 96).astype(int), 95), weights=onsets, minlength=96)
        heap = heap + (np.roll(heap, 1) + np.roll(heap, -1)) * 0.5
        k = int(np.argmax(heap))
        if heap[k] > best[0]:
            best = (heap[k], tried, (k + 0.5) / 96 * beat)
    _, bpm, start = best

    def fit(tempo, first):
        beats = np.arange(first, count / fps, 60.0 / tempo) * fps
        return np.interp(beats, np.arange(count), onsets).sum() / max(1, beats.size)
    here, by_bpm, by_s = fit(bpm, start), 0.02, 0.004
    for _ in range(40):
        moved = False
        for db, ds in ((by_bpm, 0), (-by_bpm, 0), (0, by_s), (0, -by_s)):
            if (there := fit(bpm + db, start + ds)) > here + 1e-9:
                here, bpm, start, moved = there, bpm + db, start + ds, True
        if not moved:
            by_bpm, by_s = by_bpm / 2, by_s / 2
            if by_bpm < 0.0005:
                break
    if abs(bpm - round(bpm)) < 0.06:                       # most dance music has a whole number of beats a minute
        there, first = max((fit(round(bpm), start + ds), start + ds) for ds in np.linspace(-0.012, 0.012, 25))
        if there >= here * 0.995:
            bpm, start = float(round(bpm)), first
    return bpm, start % (60.0 / bpm)


def _steady(onsets, beats, beat, fps) -> bool:
    """Do the beats stay on the grid all along? Every 16 beats, where they really are."""
    away, strong, shifts = [], [], np.linspace(-0.2 * beat, 0.2 * beat, 41)
    for s in range(0, beats.size - 16, 16):
        sums = np.interp((beats[s:s + 16][None] + shifts[:, None]) * fps, np.arange(onsets.size), onsets).sum(1)
        away.append(shifts[int(np.argmax(sums))]); strong.append(sums.max())
    away, strong = np.array(away), np.array(strong)
    if away.size:
        away = away[strong >= np.median(strong)]
    if away.size < 4:
        return True
    spread = np.percentile(away, 90) - np.percentile(away, 10)
    return not (spread > 0.07 and np.mean(np.abs(away - np.median(away)) > 0.035) > 0.3)


def _first_of_bar(beats, bands, notes, parts, punch, fps):
    """Which of the first four beats begins a bar (sound changes on bar lines), and how sure that is."""
    if beats.size < 16:
        return 0, 0.0
    starts = np.clip((beats * fps).astype(int), 0, len(bands) - 1)
    ends = np.append(starts[1:], len(bands))
    mean = lambda rows: np.array([rows[a:max(a + 1, b)].mean(0) for a, b in zip(starts, ends)])
    colour, chord = mean(np.log1p(100 * bands / (bands.max() + 1e-9))), mean(notes)
    chord = chord / (np.linalg.norm(chord, axis=1, keepdims=True) + 1e-9)
    jump = np.r_[0, np.abs(np.diff(np.log1p(mean(parts).sum(1) * 1e3)))]

    def change(rows, half):
        out = np.zeros(len(rows))
        for k in range(half, len(rows) - half):
            out[k] = np.linalg.norm(rows[k - half:k].mean(0) - rows[k:k + half].mean(0))
        return out
    hit = np.array([punch[max(0, i - 2):i + 3].max() for i in starts])
    z = lambda v: (v - v.mean()) / (v.std() + 1e-9)
    score = z(jump) + z(change(colour, 4)) + z(change(colour, 8)) + z(change(chord, 2)) + 0.5 * z(hit)
    each = np.array([score[p::4].mean() for p in range(4)])
    order = np.sort(each)
    return int(np.argmax(each)), float(order[-1] - order[-2])


def hear(path: str, span: tuple[float, float] = (70.0, 180.0)) -> Heard:
    """Listens to a file; ValueError when it cannot be read or has no beat to speak of."""
    try:
        x, rate = read(path)
    except (OSError, RuntimeError) as error:               # soundfile's errors are RuntimeErrors
        raise ValueError(f"nie da się odczytać pliku ({error})") from None
    fps = rate / HOP
    bands, notes, parts = _bands(x, rate)
    onsets, punch = _onsets(bands, fps)
    if not np.isfinite(onsets).all() or bands.max() < 1e-3:
        raise ValueError("w pliku nic nie słychać")
    bpm, start = _grid(onsets, _tempo(onsets, fps, span), fps)
    beat, end = 60.0 / bpm, len(bands) / fps
    times = np.arange(start, end - 0.05, beat)
    kick = lambda t: np.interp(t * fps, np.arange(punch.size), punch).mean()
    if kick(times + beat / 2) > kick(times):               # hats and basslines pull the grid to the off-beat, the kick knows
        start += beat / 2
    beats = np.arange(start, end - 0.05, beat)
    first, sure = _first_of_bar(beats, bands, notes, parts, punch, fps)
    place = (beats[first] + LAG_FRAMES / fps) % (4 * beat)
    return Heard(round(bpm, 3), round(float(place), 4), len(x) / rate, _steady(onsets, beats, beat, fps), sure)
