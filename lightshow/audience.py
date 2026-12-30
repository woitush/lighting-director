"""Audience clocks use the audible track and never expose its local file path."""

import base64
import json
import math
from pathlib import PurePosixPath


WAVE_POINTS_PER_SECOND = 105
WAVE_MAX_POINTS = 40000
WAVE_BANDS = ("low", "mid", "high")
POWER = {2: tuple(value ** 2 for value in range(256)), 4: tuple(value ** 4 for value in range(256))}


def _encoded(row):
    return base64.b64encode(row).decode("ascii")


def _band_rows(container, length):
    if not isinstance(container, dict):
        return None
    try:
        rows = [base64.b64decode(container[name], validate=True) for name in WAVE_BANDS]
    except (ValueError, TypeError, KeyError):
        return None
    return rows if all(len(row) == length for row in rows) else None


def _wave_picture(wave, samples, length, display_version):
    display = wave.get("display")
    rows = _band_rows(display, len(samples)) if isinstance(display, dict) and display.get("version") == display_version else None
    scale = "common" if rows is not None else "relative"
    if rows is None:
        rows = _band_rows(wave, len(samples))

    count = min(len(samples), math.ceil(length * WAVE_POINTS_PER_SECOND), WAVE_MAX_POINTS)
    if count == len(samples):
        peaks, bands = samples, rows
    else:
        peaks = bytearray(count)
        bands = [bytearray(count) for _ in WAVE_BANDS] if rows else None
        exponent = 2 if scale == "common" else 4  # legacy bytes were square-root companded
        power = POWER[exponent]
        for index in range(count):
            start, end = index * len(samples) // count, (index + 1) * len(samples) // count
            peaks[index] = max(samples[start:end])
            if rows:
                for source, target in zip(rows, bands):
                    mean = sum(power[value] for value in source[start:end]) / (end - start)
                    target[index] = round(mean ** (1 / exponent))
    picture = {"peak": _encoded(peaks), "length_s": length}
    if bands:
        picture.update(bands={name: _encoded(row) for name, row in zip(WAVE_BANDS, bands)}, band_scale=scale)
    return picture


def stored_wave(folder, path, grid, length):
    """Make a small display-only envelope from cached analysis, without opening the audio file."""
    from .waveform import DISPLAY_VERSION, RATE, _cache
    try:
        wave = json.loads(_cache(folder, path).read_text(encoding="utf-8"))["wave"]
        samples = base64.b64decode(wave["peak"], validate=True)
        rate = wave.get("rate", RATE)
        if not samples or not isinstance(rate, (int, float)) or not 1 <= rate <= 1000:
            return None
    except (OSError, ValueError, TypeError, KeyError):
        return _energy_wave(folder, path, grid, length)
    return _wave_picture(wave, samples, len(samples) / rate, DISPLAY_VERSION)


def _energy_wave(folder, path, grid, length):
    from .analysis import track_slug
    try:
        energy = json.loads((folder / f"{track_slug(path)}.energy.json").read_text(encoding="utf-8"))["energy"]
        levels = energy["rms"]
        step = energy["step"] * grid.seconds_per_bar
        if not levels or not 0 < step <= 20:
            return None
        length = length or max(step, grid.first_beat + len(levels) * step)
        n = min(len(levels), 768)
        values = bytearray()
        for i in range(n):
            low = int((i * length / n - grid.first_beat) / step)
            high = int(((i + 1) * length / n - grid.first_beat) / step)
            group = levels[max(0, low):min(len(levels), max(low + 1, high))] if high >= 0 else []
            values.append(round(255 * max(0.0, min(1.0, max(group, default=0.0)))))
        return {"peak": _encoded(values), "length_s": length}
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return None


def title(path):
    if not path:
        return None
    file = PurePosixPath(path.replace("\\", "/"))
    return file.stem if file.suffix.lower() in (".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".aiff", ".aif", ".mp4") else file.name


def info(show, grid, seconds, bpm, length, path, playing, other=None):
    rate = bpm / grid.bpm if bpm and grid.bpm > 0 else 1.0
    rate = max(0.1, min(4.0, rate))
    sections = (show.track.get("sections") or []) if show else []
    bar = grid.bar_at(seconds)
    current = next((s for s in sections if s["start_bar"] <= bar < s["end_bar"]), None)
    next_section = next((s for s in sections if s["start_bar"] > bar
                         and (current is None or s["kind"] != current["kind"])), None)
    if not length and sections:
        length = grid.seconds_at(sections[-1]["end_bar"])
    name = title(path)
    beside = title(other)
    return current, {
        "title": name, "other": beside if name and beside != name else None,
        "bpm": round(bpm, 1) if bpm else None, "playing": bool(playing),
        "remaining_s": round(max(0.0, length - seconds) / rate, 2) if name and length else None,
        "next": {"kind": next_section["kind"], "seconds": round(max(0.0, grid.seconds_at(next_section["start_bar"]) - seconds) / rate, 2)}
        if name and next_section else None,
    }
