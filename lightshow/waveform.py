"""A detailed picture of the sound for the timeline, like DJ software shows it.

RATE values per second of the track, each 0..255: the loudest sample (peak) and three bands, bass (below
250 Hz: kick, bassline), middle (250 Hz to 2.5 kHz: vocals, synths) and top (above 2.5 kHz: hi-hats, snares,
claps). The analysis rows normalize each band separately. The display rows share a single reference
so their levels can be compared. Saved next to the sections (`<slug>.wave.json`).
"""

from __future__ import annotations

import base64
import os
import json
from pathlib import Path

from .analysis import track_slug

RATE = 150                   # values per second: at the closest zoom about one per pixel
WINDOW = 2048                # samples looked at for the bands, centred on each value
LOW_HZ, HIGH_HZ = 250.0, 2500.0
MAX_SECONDS = 20 * 60        # a whole mix is not a track; longer files get no picture
VERSION = 1
DISPLAY_VERSION = 1            # independent of the legacy rows and the beat cache that uses their stamp


def _cache(folder: Path, path: str) -> Path:
    return Path(folder) / f"{track_slug(path)}.wave.json"


def _stamp(path: str) -> dict:
    st = Path(path).stat()
    return {"version": VERSION, "rate": RATE, "size": st.st_size, "mtime": int(st.st_mtime)}


def _bytes(values, top: float) -> str:
    import numpy as np
    scaled = np.clip(values / top, 0, 1) if top > 0 else np.zeros_like(values)
    return base64.b64encode((np.sqrt(scaled) * 255).round().astype("uint8").tobytes()).decode()


def _display(bands) -> dict:
    import numpy as np
    # Each row is the square root of the total power in its frequency band.
    combined = np.sqrt(np.square(bands).sum(axis=0))
    top = float(np.percentile(combined, 99.5)) or float(combined.max())
    # When a transient exceeds the reference, limit all three together to keep their proportions.
    ceiling = np.maximum(top, combined)
    relative = np.divide(bands, ceiling, out=np.zeros_like(bands), where=ceiling > 0)
    encoded = [base64.b64encode(row.tobytes()).decode() for row in (relative * 255).round().astype("uint8")]
    return {"version": DISPLAY_VERSION, **dict(zip(("low", "mid", "high"), encoded))}


def read_wave(path: str, progress=None) -> dict:
    """Analysis and display rows as base64 bytes. Raises on a file it cannot read."""
    import numpy as np
    import soundfile as sf
    with sf.SoundFile(path) as f:
        sr = f.samplerate
        if f.frames / sr > MAX_SECONDS:
            raise ValueError("plik dłuższy niż 20 minut")
        mono = np.empty(f.frames, dtype="float32")
        at = 0
        for block in f.blocks(blocksize=1 << 18, dtype="float32", always_2d=True):
            mono[at:at + len(block)] = block.mean(axis=1)
            at += len(block)
            if progress is not None:
                progress("decode", min(at, f.frames), f.frames)
        mono = mono[:at]
    hop = sr / RATE
    n = max(1, int(at / hop))
    starts = (np.arange(n) * hop).astype(np.int64)
    ends = np.minimum(((np.arange(n) + 1) * hop).astype(np.int64), at)
    peak = np.maximum.reduceat(np.abs(mono), np.minimum(starts, max(0, at - 1))) if at else np.zeros(n)
    peak = peak[:n] * (ends > starts)
    freqs = np.fft.rfftfreq(WINDOW, 1 / sr)
    low_b, mid_b, high_b = freqs < LOW_HZ, (freqs >= LOW_HZ) & (freqs < HIGH_HZ), freqs >= HIGH_HZ
    low_b[0] = False                          # the offset of the signal is not bass
    taper = np.hanning(WINDOW).astype("float32")
    bands = np.zeros((3, n))
    centre = (starts + (ends - starts) // 2).astype(np.int64)
    idx = np.arange(WINDOW) - WINDOW // 2
    for k in range(0, n if at else 0, 1024):   # 1024 windows at a time: about 8 MB
        c = centre[k:k + 1024]
        frames = mono[np.clip(c[:, None] + idx[None, :], 0, max(0, at - 1))] * taper
        power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        bands[0, k:k + len(c)] = np.sqrt(power[:, low_b].sum(axis=1))
        bands[1, k:k + len(c)] = np.sqrt(power[:, mid_b].sum(axis=1))
        bands[2, k:k + len(c)] = np.sqrt(power[:, high_b].sum(axis=1))
        if progress is not None:
            progress("bands", k + len(c), n)
    if progress is not None:
        progress("finalize", None, None)
    top = lambda v: float(np.percentile(v, 99.5)) if v.size else 0.0
    return {"rate": RATE, "n": int(n), "peak": _bytes(peak, top(peak)),
            "low": _bytes(bands[0], top(bands[0])), "mid": _bytes(bands[1], top(bands[1])),
            "high": _bytes(bands[2], top(bands[2])), "display": _display(bands)}


def load_or_read_wave(folder: Path, path: str, progress=None) -> dict | None:
    """The saved picture if it is still valid for the file, else read the file and save it. None when the
    file is missing, too long or cannot be read."""
    target = _cache(folder, path)
    try:
        stamp = _stamp(path)
    except OSError:
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        wave = data["wave"]
        display = wave.get("display") if isinstance(wave, dict) else None
        if data.get("stamp") == stamp and isinstance(display, dict) and display.get("version") == DISPLAY_VERSION:
            return wave
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:
        wave = read_wave(path, progress) if progress is not None else read_wave(path)
    except Exception:                         # unknown format, broken file, too long
        return None
    try:                                      # saving is a bonus: a full disk never loses the picture just read
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps({"track": path, "stamp": stamp, "wave": wave}) + "\n", encoding="utf-8")
        temp.replace(target)
    except OSError:
        pass
    return wave
