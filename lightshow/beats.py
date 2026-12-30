"""The automation hears the track: kicks, claps, hi-hats and sudden silence, straight from the sound (waveform.py).

`find` turns the sound into events once per track; the show keeps them (track["beats"], in bars) with the owner's
"Czułość" (track["sense"], 0..1; absent or 0: the automation plays as it always did). `strike` lays them over the
automation's light while the show plays, so the slider acts at once and nothing is composed again:
  - a kick lights the PARs in the pattern's own colours and between kicks they fall back; the higher the sense, the
    shorter (0.2 s down to about 0.06 s) and deeper;
  - a clap or snare lights the COBs; at a high sense hi-hats light one PAR at a time;
  - where the music stops for a moment, the light stops too; just before a drop it goes dark for a blink;
  - the calm parts (break) are left alone.
The owner's own blocks are never touched. The room as a whole never flashes faster than CALM_PER_S (the rule
flicker.py keeps for patterns): kicks and claps share that allowance, and kicks that come quicker than it run through
the PARs two at a time.
"""

from __future__ import annotations

import base64
from bisect import bisect_right
from functools import lru_cache
import json
import math
import os
from pathlib import Path

from .analysis import track_slug
from .effects import COBS, HEADS, PARS, WHITE
from .flicker import CALM_PER_S

VERSION = 1
DEFAULT = 0.5                        # of a show nobody has touched yet
KINDS = ("kick", "clap", "hat")
APART_S = 1 / CALM_PER_S
WEIGHT = {"intro": 0.6, "groove": 1.0, "build": 1.0, "drop": 1.15, "break": 0.0, "outro": 0.6}
# Far apart in the room, together a quarter of it. With fewer than six PARs some places stay empty: the hits meant for
# them show nothing, so that the lamps that are there do not flash more often than they would among six.
PAIRS = tuple(tuple(PARS[n] for n in places if n < len(PARS)) for places in ((0, 4), (2, 5), (1, 3)))
PLACES = max(6, len(PARS))           # where the hats go round
TOP = 0.8                            # what a full slider means: above it some tracks flash the room too fast
STEPS = 20                           # the slider's effect on which events count, in this many steps


class Beats(dict):
    """A track's events. Never changed once made, so copies of a show (undo keeps many) share them."""
    def __copy__(self): return self
    def __deepcopy__(self, _): return self


@lru_cache(maxsize=32)
def _strobe_hits(ref, seconds_per_bar: float, kick=True, clap=True):
    """Strong kick and snare onsets, at their positions in the audio, with room between flashes."""
    events = sorted((at, power) for kind, allowed in (("kick", kick), ("clap", clap)) if allowed
                    for at, power in ref.beats[kind] if power >= 0.26)
    chosen = []
    for at, _ in events:
        if not chosen or (at - chosen[-1]) * seconds_per_bar >= APART_S:
            chosen.append(at)
    return chosen


def strobe_pulse(track: dict, bar: float, seconds_per_bar: float, *, since_bar: float | None = None, gains=None) -> bool:
    beats = track.get("beats")
    if not beats:
        return False
    gains = gains or {}
    hits = _strobe_hits(_Ref(beats), seconds_per_bar, gains.get("kick", 1.0) >= .25, gains.get("clap", 1.0) >= .25)
    index = bisect_right(hits, bar + 1e-8) - 1
    return index >= 0 and (since_bar is None or hits[index] + 1e-8 >= since_bar) and (
        bar - hits[index]) * seconds_per_bar < 0.075


# ---- hearing

def _peaks(rise, least: float, gap: int) -> list[int]:
    import numpy as np
    out, reach = [], 5
    for i in np.flatnonzero(rise > least).tolist():
        if rise[i] >= rise[max(0, i - reach):i + reach + 1].max() and (not out or i - out[-1] >= gap):
            out.append(i)
    return out


def find(wave: dict, grid) -> dict:
    """{"kick" | "clap" | "hat": [[bar, strength 0..1], ...], "stop": [[from bar, to bar], ...]}."""
    import numpy as np
    rate = wave["rate"]
    rows = {k: (np.frombuffer(base64.b64decode(wave[k]), np.uint8) / 255.0) ** 2 for k in ("peak", "low", "mid", "high")}

    def rise(row):
        """How much louder than 20 ms ago, against what this part of the track usually does."""
        up = np.zeros_like(row)
        up[3:] = np.maximum(0, row[3:] - row[:-3])
        some = up[up > 0]
        if not some.size:
            return up
        whole, block = np.percentile(some, 98), rate * 8
        near = np.repeat([np.percentile(up[k:k + block], 98) for k in range(0, len(up), block)], block)[:len(up)]
        return up / np.maximum(1e-9, 0.6 * whole + 0.4 * near)
    low, mid, high = rise(rows["low"]), rise(rows["mid"]), rise(rows["high"])
    bar = lambda i: grid.bar_at((i + 0.5) / rate)

    def fits(at: float) -> float:
        """The music's own grid: what falls on a beat counts more than what falls between."""
        beat = (at - 1) * 4
        off = lambda part: abs((beat * part + 0.5) % 1 - 0.5) / part * grid.seconds_per_bar / 4
        return 1.0 if off(1) < 0.05 else 0.75 if off(2) < 0.04 else 0.55 if off(4) < 0.03 else 0.4

    def events(row, least, gap):
        return [[round(bar(i), 4), round(min(1.0, float(row[i])) * fits(bar(i)), 2)] for i in _peaks(row, least, gap)]
    out = {"kick": events(low, 0.3, 13), "clap": events(np.sqrt(mid * high), 0.35, 20), "hat": events(high, 0.3, 11)}

    # Silence: the sound gone for 0.12 to 2 s in the middle of a loud part.
    quiet, stops, start = rows["peak"] < 0.02, [], None
    loud = np.convolve(rows["peak"], np.ones(rate * 2) / (rate * 2), "same") > 0.12
    for i, q in enumerate([*quiet.tolist(), False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if 0.12 * rate <= i - start <= 2 * rate and loud[max(0, start - 1)] \
                    and (not stops or bar(start) - stops[-1][0] >= APART_S / grid.seconds_per_bar):
                stops.append([round(bar(start), 4), round(bar(i), 4)])
            start = None
    return Beats(out | {"stop": stops})


def load(folder: Path, path: str, grid, make: bool = False, progress=None) -> dict | None:
    """The track's events, saved next to its sections (`<slug>.beats.json`); None when they are not known (yet).
    make: listen to the file now if need be (a second or two, never on the light thread)."""
    from .waveform import _cache, _stamp, read_wave
    target = Path(folder) / f"{track_slug(path)}.beats.json"
    try:
        stamp = {**_stamp(path), "beats": VERSION, "bpm": grid.bpm, "first_beat": grid.first_beat}
    except OSError:
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        if data["stamp"] == stamp and problem(data["beats"]) is None:
            return Beats(data["beats"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    if not make:
        return None
    def read():
        return read_wave(path, progress) if progress is not None else read_wave(path)
    try:
        try:
            seen = json.loads(_cache(folder, path).read_text(encoding="utf-8"))
            wave = seen["wave"] if seen["stamp"] == _stamp(path) else read()
        except (OSError, ValueError, KeyError):
            wave = read()
        found = find(wave, grid)
    except Exception:                         # noqa: BLE001 — unknown format, broken file, too long
        return None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps({"track": path, "stamp": stamp, "beats": found}) + "\n", encoding="utf-8")
        temp.replace(target)
    except OSError:
        pass
    return found


def problem(beats) -> str | None:
    """Why these events cannot be played; None: they can."""
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    try:
        for kind in (*KINDS, "stop"):
            rows = beats[kind]
            if not all(len(r) == 2 and number(r[0]) and number(r[1]) for r in rows) or any(a[0] > b[0] for a, b in zip(rows, rows[1:])):
                return f"złe uderzenia ({kind})"
    except (KeyError, TypeError):
        return "złe uderzenia"
    return None


# ---- playing

@lru_cache(maxsize=128)
def _chosen(ref: "_Ref", step: int, seconds_per_bar: float) -> dict[str, tuple[list, list, list]]:
    """kind -> (bars, strengths, who: 0 all of them, 1..3 one pair) of the events that count at this sense."""
    least, apart, same = 0.95 - 0.8 * step / STEPS, APART_S / seconds_per_bar, 0.05 / seconds_per_bar
    out = {kind: ([], [], []) for kind in KINDS}

    def add(kind, bar, strength, who=0):
        for row, value in zip(out[kind], (bar, strength, who)):
            row.append(value)
    # The room's allowance: the strong ones first come, first served; a kick and a clap together are one flash.
    rows = sorted((bar, kind, strength) for kind in ("kick", "clap") for bar, strength in ref.beats[kind] if strength >= least)
    room, pair, quick = -1e9, 0, -1e9
    strong = [b for b, k, s in rows if s >= 0.75]
    for bar, kind, strength in rows:
        soon = bisect_right(strong, bar + same)
        waits = strength < 0.75 and soon < len(strong) and strong[soon] - bar < apart      # a stronger one is about to come
        if bar - room < same or bar - room >= apart and not waits:
            if bar - room >= apart:
                room = bar
            add(kind, bar, strength)
        elif kind == "kick" and bar - max(quick, room) >= 0.1 / seconds_per_bar:
            pair, quick = pair % len(PAIRS) + 1, bar
            add(kind, bar, strength, pair)
    last = -1e9
    for bar, strength in ref.beats["hat"]:                 # one lamp at a time: the room does not flash
        if strength >= least and bar - last >= 0.09 / seconds_per_bar:
            last = bar
            add("hat", bar, strength)
    return out


def shown(track: dict, seconds_per_bar: float) -> list[list]:
    """[bar, kind] of every hit that plays now, for drawing them on the timeline."""
    out = []
    if track.get("sense") and track.get("beats"):
        ref, cached = _Ref(track["beats"]), {}
        for section in track.get("sections") or [{"start_bar": 1, "end_bar": 10_000}]:
            cuts = sorted({section["start_bar"], section["end_bar"], *(b[k] for b in track.get("style_blocks") or [] for k in ("start_bar", "end_bar")
                                                                      if section["start_bar"] < b[k] < section["end_bar"])})
            for a, b in zip(cuts, cuts[1:]):
                sense = sense_at(track, a)
                if sense < 0.03:
                    continue
                for kind, (bars, _, _) in _chosen(ref, max(1, round(sense * STEPS)), seconds_per_bar).items():
                    if kind != "hat" or sense > 0.6:
                        out += [[bar, kind] for bar in bars[bisect_right(bars, a - 1e-9):bisect_right(bars, b - 1e-9)]]
    return sorted(out)


class _Ref:
    """Lets a dict be a cache key by identity (and keeps it alive while it is one)."""
    def __init__(self, beats): self.beats = beats
    def __hash__(self): return id(self.beats)
    def __eq__(self, other): return self.beats is other.beats


def sense_at(track: dict, bar: float, weighted: bool = True) -> float:
    """How strongly the hits show at this bar: the slider, the kind of section (if `weighted`) and the style playing there."""
    sense = track.get("sense")
    if not sense or not track.get("beats"):
        return 0.0
    section = next((s for s in track.get("sections") or [] if s["start_bar"] <= bar < s["end_bar"]), None)
    style = next((b["style"] for b in track.get("style_blocks") or [] if b["start_bar"] <= bar < b["end_bar"]), track.get("style"))
    from .presets import get
    spec = get(style, track.get("presets")) if style else None
    lean = {"rare": 0.45, "often": 1.3}.get(spec["blink"], 1.0) if spec else 1.0
    return min(TOP, sense * TOP * lean * (WEIGHT.get(section["kind"] if section else "groove", 1.0) if weighted else 1.0))


def strike(track: dict, frame: dict, bar: float, seconds_per_bar: float, busy: bool = False, *, accent_gain=None) -> set[str]:
    """The hits over the automation's light; returns the lamps it gave light to. Lamps in a strobe keep it.
    `busy`: the pattern playing there flashes quickly by itself just now, so nothing is added to it."""
    sense = sense_at(track, bar)
    if _dark(track, bar, sense, seconds_per_bar):
        for key, state in frame.items():
            if key in PARS or key in COBS or key in HEADS:
                state.intensity, state.strobe_hz = 0.0, 0.0
        return set()
    if sense < 0.03 or busy:
        return set()
    ref, step, lit = _Ref(track["beats"]), max(1, round(sense * STEPS)), set()
    gains = accent_gain or {}
    kick_gain = gains.get("kick", 1.0)

    def light(kind: str, pair: int | None, hold: float, fall: float) -> tuple[float, float, int]:
        """(how bright the last hit still is, seconds since it, its number) for all lamps or one pair; a quick kick,
        which only a pair shows, is softer, so that a run of them stays a chase and not a flashing room."""
        bars, power, who = _chosen(ref, step, seconds_per_bar)[kind]
        n = bisect_right(bars, bar) - 1
        while n >= 0 and pair and who[n] not in (0, pair):
            n -= 1
        if n < 0:
            return 0.0, 1e9, 0
        ago = (bar - bars[n]) * seconds_per_bar
        return min(1.0, 0.45 + power[n]) * (0.65 if who[n] else 1.0) * math.exp(-max(0.0, ago - hold) / fall), ago, n

    beat = seconds_per_bar / 4
    fall = 0.2 - 0.15 * sense
    rest = next((s.color for k in PARS if (s := frame.get(k)) and s.intensity > 0.05), None)
    for index, lamps in enumerate(PAIRS, 1):
        flash, ago, _ = light("kick", index, 0.03, fall)
        if ago > 2.2 * beat + 0.15:                        # no kick here: the pattern plays as it is
            continue
        between = 1 - (0.25 + 0.65 * sense) * min(1.0, (2.2 * beat + 0.15 - ago) / 0.15)
        for key in lamps:
            state = frame.get(key)
            if state is None or state.strobe_hz > 0:
                continue
            own = state.intensity
            level = max(own * (between + (1 - between) * flash), flash * (0.25 + 0.6 * sense))
            state.intensity = level if kick_gain == 1 else own + (level - own) * kick_gain
            if own <= 0.02 and flash * kick_gain > 0.02:   # dark in the pattern: it borrows the pattern's colour
                state.color = rest or (state.color if state.color != WHITE else WHITE)
                lit.add(key)
    flash, _, _ = light("clap", None, 0.03, 0.13 - 0.08 * sense)
    flash *= gains.get("clap", 1.0)
    for key in COBS:
        state = frame.get(key)
        if state is not None and state.strobe_hz <= 0 and flash * (0.3 + 0.6 * sense) > max(0.02, state.intensity):
            state.intensity = flash * (0.3 + 0.6 * sense)
            lit.add(key)
    if sense > 0.6 and (kick_gain <= .05 or light("kick", None, 0.03, fall)[1] > 0.1):
        flash, _, n = light("hat", None, 0.02, 0.05)
        flash *= gains.get("hat", 1.0)
        key = PARS[n * 5 % PLACES] if n * 5 % PLACES < len(PARS) else None
        state = frame.get(key)
        if state is not None and state.strobe_hz <= 0 and flash > 0.05:
            state.intensity = max(state.intensity, flash * 1.6 * (sense - 0.3))
            lit.add(key)
    return lit


def since(track: dict, kind: str, bar: float, seconds_per_bar: float) -> float | None:
    """Seconds since the last hit of this kind that counts for the whole room; None: the automation does not listen here."""
    sense = sense_at(track, bar)
    if sense < 0.03:
        return None
    bars, _, who = _chosen(_Ref(track["beats"]), max(1, round(sense * STEPS)), seconds_per_bar)[kind]
    n = bisect_right(bars, bar) - 1
    while n >= 0 and who[n]:
        n -= 1
    return (bar - bars[n]) * seconds_per_bar if n >= 0 else 1e9


def dark(track: dict, bar: float, seconds_per_bar: float) -> bool:
    """Is it one of the short dark moments (a stop in the music, the blink before a drop)?"""
    return bool(track.get("sense") and track.get("beats")) and _dark(track, bar, sense_at(track, bar), seconds_per_bar)


def _dark(track: dict, bar: float, sense: float, seconds_per_bar: float) -> bool:
    if sense >= 0.25:
        stops = track["beats"]["stop"]
        n = bisect_right(stops, [bar, math.inf]) - 1
        if n >= 0 and bar < stops[n][1]:
            return True
    drop = next((s["start_bar"] for s in track.get("sections") or [] if s["kind"] == "drop" and s["start_bar"] > bar), None)
    if drop is None or (drop - bar) * seconds_per_bar > 0.22:
        return False
    whole = sense_at(track, bar, weighted=False)           # the blink before a drop, out of a calm part too
    return whole >= 0.2 and (drop - bar) * seconds_per_bar <= min(0.22, 0.3 * whole)
