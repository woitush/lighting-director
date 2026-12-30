"""Step B: reading the music itself.

For each quarter bar of the track's grid: how loud it is (rms) and how much bass / kick it has
(power below 150 Hz). Both 0..1, relative to the loud parts of the same track. Saved next to the
sections (`<slug>.energy.json`) and reused until the file or its beat grid changes.

Breaks are where the kick drops out for at least two 4-bar phrases between loud parts; a quiet
start is the intro and a quiet end the outro, not breaks. This is only used for tracks without
VirtualDJ break markers; markers and your own sections still win.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .analysis import PHRASE, track_slug

STEP = 0.25                  # bars per value
LOW_HZ = 150.0
BASS_RATE = 2000             # the signal kept for the bass band, samples per second
MAX_SECONDS = 3 * 3600
QUIET = 0.45                 # a phrase whose bass is below this share of the loud phrases is quiet
MIN_BREAK_PHRASES = 2
VERSION = 1


def _cache(folder: Path, track) -> Path:
    return Path(folder) / f"{track_slug(track.path)}.energy.json"


def _stamp(track) -> dict:
    p = Path(track.path)
    st = p.stat()
    return {"version": VERSION, "size": st.st_size, "mtime": int(st.st_mtime),
            "bpm": round(track.grid.bpm, 6), "first_beat": round(track.grid.first_beat, 6)}


def load_energy(folder: Path, track) -> dict | None:
    """The saved energy of a track, if it is still valid for that file and beat grid."""
    try:
        data = json.loads(_cache(folder, track).read_text(encoding="utf-8"))
        if data.get("stamp") != _stamp(track):
            return None
        return data["energy"]
    except (OSError, ValueError, KeyError):
        return None


def _read(path: str, progress=None):
    """Mono signal: full-band energy per sample is summed on the fly, bass kept at BASS_RATE."""
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if f.frames / sr > MAX_SECONDS:
            raise ValueError("plik dłuższy niż 3 godziny")
        q = max(1, sr // BASS_RATE)
        squares, bass = [], []
        seen = 0
        carry = np.zeros(0, dtype="float32")
        for block in f.blocks(blocksize=1 << 18, dtype="float32", always_2d=True):
            mono = block.mean(axis=1)
            squares.append(mono * mono)
            mono = np.concatenate([carry, mono])
            usable = mono.size - mono.size % q
            bass.append(mono[:usable].reshape(-1, q).mean(axis=1))
            carry = mono[usable:]
            seen += len(block)
            if progress is not None:
                progress(min(seen, f.frames), f.frames)
    return sr, np.concatenate(squares) if squares else np.zeros(0), sr / q, np.concatenate(bass) if bass else np.zeros(0)


def _curve(track, sr, squares, bass_rate, bass) -> dict:
    import numpy as np
    grid = track.grid
    seconds = squares.size / sr
    end_bar = max(1 + STEP, math.ceil(grid.bar_at(seconds) - 1e-6))
    slots = int(round((end_bar - 1) / STEP))
    rms, low = np.zeros(slots), np.zeros(slots)
    for k in range(slots):
        a, b = grid.seconds_at(1 + k * STEP), grid.seconds_at(1 + (k + 1) * STEP)
        i, j = max(0, int(a * sr)), min(squares.size, int(b * sr))
        if j > i:
            rms[k] = math.sqrt(float(squares[i:j].mean()))
        i, j = max(0, int(a * bass_rate)), min(bass.size, int(b * bass_rate))
        if j - i >= 8:
            seg = bass[i:j] - bass[i:j].mean()
            spec = np.abs(np.fft.rfft(seg)) ** 2
            freqs = np.fft.rfftfreq(seg.size, 1 / bass_rate)
            low[k] = math.sqrt(float(spec[(freqs > 20) & (freqs <= LOW_HZ)].sum()) / seg.size)

    def norm(v):
        top = float(np.percentile(v, 95)) if v.size else 0.0
        return [round(min(1.0, x / top), 3) if top > 0 else 0.0 for x in v]

    return {"step": STEP, "rms": norm(rms), "low": norm(low)}


def compute_energy(folder: Path, track, *, persist: bool = True, progress=None) -> dict | None:
    """Energy of a track: from the saved file, else read the audio (about a second) and save it.
    None when the file is missing or cannot be read."""
    cached = load_energy(folder, track)
    if cached is not None:
        return cached
    try:
        stamp = _stamp(track)
        samples = _read(track.path, progress) if progress is not None else _read(track.path)
        if progress is not None:
            progress(None, None)
        energy = _curve(track, *samples)
    except Exception:                       # missing file, unknown format, broken file
        return None
    if not persist:
        return energy
    target = _cache(folder, track)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps({"track": track.path, "stamp": stamp, "energy": energy}) + "\n", encoding="utf-8")
    temp.replace(target)
    return energy


def per_bar(energy: dict, key: str = "low") -> list[float]:
    n = int(round(1 / energy["step"]))
    v = energy[key]
    return [round(sum(v[i:i + n]) / len(v[i:i + n]), 3) for i in range(0, len(v), n)]


def break_bars(track, energy: dict) -> list[tuple[int, int]]:
    """(first bar, first bar after) of each break: two or more quiet 4-bar phrases between loud ones."""
    bars = per_bar(energy, "low")
    phrases = [sum(bars[i:i + PHRASE]) / len(bars[i:i + PHRASE]) for i in range(0, len(bars), PHRASE)]
    if len(phrases) < 3:
        return []
    loud = sorted(phrases)[int(0.8 * (len(phrases) - 1))]
    quiet = [p < QUIET * loud for p in phrases]
    out, k = [], 0
    while k < len(quiet):
        if not quiet[k]:
            k += 1
            continue
        j = k
        while j < len(quiet) and quiet[j]:
            j += 1
        if k > 0 and j < len(quiet) and j - k >= MIN_BREAK_PHRASES:
            out.append((1 + PHRASE * k, 1 + PHRASE * j))
        k = j
    return out


def sections_from_bass(low: list[float]):
    """Parts to the bar from the bass of each bar: where it comes back after a break is a drop (16 bars, then groove),
    the bars before that build up. None when no break can be heard."""
    from .analysis import AUDIO_CONFIDENCE, DROP_BARS, INTRO_BARS, OUTRO_BARS, Section
    if len(low) < 32:
        return None
    loud = sorted(low)[int(0.8 * (len(low) - 1))]
    runs: list[list] = []                                # [bass on?, first bar, first bar after]
    for bar, value in enumerate(low, 1):
        on = value >= 0.5 * loud and loud > 0
        if runs and runs[-1][0] == on:
            runs[-1][2] = bar + 1
        else:
            runs.append([on, bar, bar + 1])
    while len(runs) > 2:                                 # a fill or a short stop belongs to what is around it
        k = min(range(1, len(runs) - 1), key=lambda n: runs[n][2] - runs[n][1])
        if runs[k][2] - runs[k][1] >= PHRASE:
            break
        runs[k - 1:k + 2] = [[runs[k - 1][0], runs[k - 1][1], runs[k + 1][2]]]
    if len(runs) > 1 and runs[0][2] - runs[0][1] < PHRASE:
        runs[0:2] = [[runs[1][0], runs[0][1], runs[1][2]]]
    if len(runs) > 1 and runs[-1][2] - runs[-1][1] < PHRASE:
        runs[-2:] = [[runs[-2][0], runs[-2][1], runs[-1][2]]]
    out = []

    def add(kind, a, b):
        if b > a:
            out.append(Section(kind, a, b, AUDIO_CONFIDENCE, "bass"))

    def quiet(a, b):                                     # a break; its end builds up
        up = 8 if b - a >= 12 else 4
        add("break", a, b - up)
        add("build", b - up, b)

    for before, run in zip(runs, runs[1:]):              # the kick comes in inside this bar: the part starts with the next
        if run[0] and low[run[1] - 1] < 0.8 * low[run[1]]:
            run[1] += 1; before[2] = run[1]
    after_break, last = False, len(runs) - 1
    for n, (on, a, b) in enumerate(runs):
        if n == 0:
            if on or b - a > INTRO_BARS + 8:
                middle = a + min(INTRO_BARS, (b - a) // 2)
                add("intro", a, middle)
                if not on and last > 0:
                    quiet(middle, b)
                    after_break = True
                    continue
                a = middle
            else:
                add("intro", a, b)
                continue
        if not on:
            if n == last:
                add("outro", a, b)
            else:
                quiet(a, b)
                after_break = True
            continue
        end = b
        if n == last and b - a > OUTRO_BARS:
            end = max(b - OUTRO_BARS, a + min(DROP_BARS, (b - a) // 2))
        drop = a + DROP_BARS if end - a >= DROP_BARS + PHRASE else end
        if after_break:                                  # the drop is where nearly all of the bass is back
            full = next((k for k in range(a, end) if low[k - 1] >= 0.65 * loud and sum(low[k - 1:min(k + 3, end - 1)]) >= 0.65 * loud * len(low[k - 1:min(k + 3, end - 1)])), end)
            if a < full < min(a + PHRASE, end):          # a rise and a stop just before it: still the build-up
                out[-1].end_bar = a = full
                drop = full + DROP_BARS if end - full >= DROP_BARS + PHRASE else end
            elif full - a >= PHRASE:
                add("build" if full < end and full - a <= 16 else "groove", a, full)
                a, drop = full, full + DROP_BARS if end - full >= DROP_BARS + PHRASE else end
            add("drop", a, drop)
            add("groove", drop, end)
        else:
            add("groove", a, end)
        if n == last:
            add("outro", end, b)
        after_break = False
    return out if any(s.kind == "drop" for s in out) else None


def audio_sections(track, energy: dict):
    """Sections like the marker analysis, with breaks found in the audio."""
    from .analysis import AUDIO_CONFIDENCE, Section, sections_for
    from .vdj_db import Track
    grid = track.grid
    length = track.length_s or grid.seconds_at(1 + len(energy["low"]) * energy["step"])
    breaks = [(grid.seconds_at(a), grid.seconds_at(b)) for a, b in break_bars(track, energy)]
    if not breaks:
        return None
    found = sections_for(Track(grid, length, breaks, track.path))
    return [Section(s.kind, s.start_bar, s.end_bar, AUDIO_CONFIDENCE, "audio") for s in found]


def main(argv=None) -> int:
    """Read the audio of library tracks ahead of time: `python -m lightshow.audio [--all]`
    (default: only tracks without VirtualDJ break markers)."""
    import argparse
    import time
    from .analysis import ANALYSIS_DIR
    from .vdj_db import load_tracks
    from .vdj_library import databases
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--vdj-db", help="jedna baza; bez tego wszystkie z ustawień")
    args = ap.parse_args(argv)
    found = {key: t for db in ([Path(args.vdj_db)] if args.vdj_db else reversed(databases())) for key, t in load_tracks(db).items()}
    tracks = [t for t in found.values() if args.all or not t.breaks]
    done = failed = 0
    started = time.time()
    for n, t in enumerate(tracks, 1):
        if compute_energy(ANALYSIS_DIR, t) is None:
            failed += 1
        else:
            done += 1
        if n % 25 == 0 or n == len(tracks):
            print(f"{n}/{len(tracks)}  gotowe {done}  nie da się {failed}  {time.time() - started:.0f} s", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
