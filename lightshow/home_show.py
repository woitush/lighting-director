"""The home lamps' own part of the show: Hue spots, Hexa, Glide, the strips and the monitor lamp.

Without it they only follow the stage lamps nearest to them (home.py). Here they get ideas of their own, in the colours
the show has at that moment (or colours the owner chose):
  - the automation gives every section something of theirs: slow colours in calm parts, a wave along the spots, colours
    changing places on the beat or a pulse on the kick in a groove, a wave that speeds up in a build, everything at
    once on a drop. The strips are slow lamps: they only change colour every two bars, and go down just before a drop.
  - a block of the owner's on the "Dom" lane (effect "home") wins over it on the lamps it names.
Params of such a block: {"look": one of LOOKS, "lamps": [GROUPS...], "colors": ["#rrggbb", ...] or absent (the show's),
"level": 0..1, "tempo": one step, wave or flash takes this many bars (TEMPOS; absent: as each look was made),
"curve": how strong it is from start to end (curve.py), "skip": bars cut off its beginning}. track["home"] == "follow" switches the automation's ideas off.
Everything is a function of the show and the bar, so stills, playing and the strips' head start agree.
"""

from __future__ import annotations

import colorsys
import math
import random
import re
import zlib

from . import curve
from .effects import HEADS, PARS, color
from .flicker import CALM_PER_S
from .home import FULL
from .show import Item, Show

GROUPS = {"spots": "spot", "hexa": "hexa", "glide": "glide", "strips": "strip", "back": "back"}     # ours -> kind of lamp
QUICK = ("spots", "hexa", "glide")
LOOKS = {"color": "Stały kolor", "drift": "Przelew", "wave": "Fala", "swap": "Zamiana kolorów", "pulse": "Puls",
         "rainbow": "Tęcza", "hit": "Błysk", "dark": "Ciemno"}
NAMES = LOOKS | {"rush": "Fala, coraz szybciej"}
TEMPOS = (8, 4, 2, 1, 0.5, 0.25, 0.125, 0.0625)       # in bars
# What the automation gives a section: a new idea every so many bars, the ideas, brightness at its start and end.
AUTO = {"intro": (16, ("drift",), 0.45, 0.6), "groove": (16, ("wave", "pulse", "swap"), 0.8, 0.8), "break": (16, ("drift",), 0.4, 0.4),
        "build": (1000, ("rush",), 0.4, 1.0), "drop": (8, ("swap", "wave", "pulse"), 1.0, 1.0), "outro": (16, ("drift",), 0.5, 0.2)}
SLOW_BARS = 4                 # a slow lamp keeps its colour this long: its order takes most of a second to arrive
STRIP_BARS = 2                # ... the strips: twice as lively, but
HOLD_S = 3.4                  # ... never shorter than this: a strip takes an order every 3 s (ha.py)
BEFORE_DROP = 0.35            # the strips' part of their brightness just before a drop, so that they open with it
WINDOW_BARS = 2               # the show's colours are read this often
SAMPLES = 5                   # ... from this many moments
MAX_COLORS = 4
SPARE = ((1.0, 0.13, 0.31), (0.13, 0.38, 1.0))        # an owner's block over a dark show
STAGED_COLOURS = ((0.23, 0.37, 1.0), (0.52, 0.19, 0.9))  # the room opens even before the stage gives it a palette


# ---- the owner's blocks

def problem(params: dict) -> str | None:
    """Why a block cannot be played; None: it can."""
    if params.get("look") not in LOOKS:
        return "nieznany efekt świateł domowych"
    lamps, colors, level = params.get("lamps"), params.get("colors"), params.get("level", 1.0)
    if not isinstance(lamps, list) or not lamps or any(not isinstance(g, str) or g not in GROUPS for g in lamps):
        return "wybierz co najmniej jedne światła domowe"
    if colors is not None and (not isinstance(colors, list) or not 1 <= len(colors) <= MAX_COLORS
                               or not all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors)):
        return f"kolory świateł domowych: od jednego do {MAX_COLORS}"
    if not _number(level) or not 0 <= level <= 1:
        return "jasność świateł domowych: od 0 do 100%"
    if params.get("tempo") is not None and (not _number(params["tempo"]) or params["tempo"] not in TEMPOS):
        return "tempo świateł domowych: od 8 taktów do 1/16 taktu"
    if not _number(params.get("skip", 0.0)):
        return "zły początek klocka świateł domowych"
    return None


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


# ---- the automation's ideas

def _style(track: dict, bar: float) -> dict | None:
    from .presets import get
    name = next((b["style"] for b in track.get("style_blocks") or [] if b["start_bar"] <= bar < b["end_bar"]), track.get("style"))
    return get(name, track.get("presets")) if name else None


def on(track: dict) -> bool:
    return track.get("home") != "follow" and not track.get("auto_mute")


def _idea(track: dict, number: int, bar: float) -> tuple[float, float, str]:
    """(start, end, look) of the automation's idea at this bar of section `number`."""
    s = track["sections"][number]
    every, looks, _, _ = AUTO.get(s["kind"], AUTO["groove"])
    phrase = int((bar - s["start_bar"]) // every)
    start = s["start_bar"] + phrase * every
    first = random.Random(zlib.crc32(str(track.get("path", "")).encode())).randrange(3)      # tracks differ, a track does not
    look = looks[(first + number + phrase) % len(looks)]
    if look in ("swap", "pulse") and (spec := _style(track, start)) and spec["blink"] == "rare":
        look = "wave"
    return start, min(s["end_bar"], start + every), look


def _home_track(track: dict) -> dict:
    sections = track.get("director_home_sections")
    return track | {"sections": sections} if sections else track


def _staged_gains(section: dict, bar: float) -> dict[str, float]:
    kind = section["kind"]
    if kind == "intro":
        elapsed = bar - section["start_bar"]
        length = section["end_bar"] - section["start_bar"]
        wall_at, spots_at = min(4.0, length * 0.25), min(12.0, length * 0.75)
        ramp = lambda start: max(0.0, min(1.0, (elapsed - start) / max(0.25, min(2, length * 0.18))))
        return {"strips": 1.0, "back": 0.44, "hexa": 0.62 * ramp(wall_at),
                "glide": 0.56 * ramp(wall_at), "spots": 0.48 * ramp(spots_at)}
    if kind == "break":
        return {"strips": 0.58, "back": 0.23, "hexa": 0.12}
    if kind == "outro":
        return {"strips": 0.68, "back": 0.38, "glide": 0.26}
    return dict.fromkeys(GROUPS, 1.0)


def plan(track: dict) -> list[dict]:
    """The automation's ideas from the first bar to the last, for drawing them on the timeline."""
    track = _home_track(track)
    out = []
    if on(track):
        for number, s in enumerate(track.get("sections") or []):
            bar = s["start_bar"]
            while bar < s["end_bar"]:
                start, end, look = _idea(track, number, bar)
                out.append({"start": start, "end": end, "look": look, "label": NAMES[look]})
                bar = end
    return out


# ---- the show's colours

def palette(show: Show, rig, bar: float) -> list[tuple]:
    """The strongest colours (at most three) of the stage lamps around this bar; [] when they are dark."""
    from .engine import render
    track = show.track if isinstance(show.track, dict) else {}
    a = 1 + math.floor((bar - 1) / WINDOW_BARS) * WINDOW_BARS
    b = a + WINDOW_BARS
    section = next((s for s in track.get("sections") or [] if s["start_bar"] <= bar < s["end_bar"]), None)
    if section:
        a, b = max(a, section["start_bar"]), min(b, section["end_bar"])
    skip = ("home", "hit", "strobe", "blackout", "fade", "laser", "uv", "fog", "stage_scene")
    calm = Show({k: v for k, v in track.items() if k not in ("sense", "beats")}, show.grid,
                [i for i in show.items if i.effect not in skip and i.end_bar > a and (i.start_bar < b or i.start_bar <= 1)])
    found: list[list] = []                                 # [weight, hue, colour]
    white = 0.0
    for k in range(SAMPLES):
        frame = render(calm, rig, show.grid.seconds_at(a + (k + 0.5) / SAMPLES * (b - a)))
        for key in (*PARS, *HEADS):
            state = frame.get(key)
            if state is None or state.intensity < 0.05:
                continue
            hue, sat, top = colorsys.rgb_to_hsv(*state.color)
            if sat < 0.25 or top < 0.05:
                white += state.intensity
                continue
            near = next((f for f in found if abs((f[1] - hue + 0.5) % 1 - 0.5) < 0.07), None)
            if near:
                near[0] += state.intensity
            else:
                found.append([state.intensity, hue, tuple(v / top for v in state.color)])
    found.sort(key=lambda f: -f[0])
    colours = [c for w, _, c in found[:3] if w >= 0.12 * found[0][0]]
    return colours or ([(1.0, 1.0, 1.0)] if white else [])


def _pair(colours) -> list[tuple]:
    """At least two colours: a single one gets its neighbour, so that a wave or a swap can be seen."""
    if len(colours) > 1:
        return list(colours)
    hue, sat, top = colorsys.rgb_to_hsv(*colours[0])
    return [colours[0], colorsys.hsv_to_rgb((hue + 0.1) % 1, sat, top) if sat > 0.1 else (1.0, 0.75, 0.45)]


# ---- drawing

def _mix(a, b, f: float) -> tuple:
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def _along(colours: list[tuple], at: float) -> tuple:
    at %= len(colours)
    return _mix(colours[int(at) % len(colours)], colours[(int(at) + 1) % len(colours)], at % 1)


def _hue(h: float) -> tuple:
    return colorsys.hsv_to_rgb(h % 1, 1.0, 1.0)


class _Beat:
    """The hit the pulses go by: a kick the automation hears, or the beat of the grid where it does not listen."""

    def __init__(self, track: dict, bar: float, seconds_per_bar: float, steady: bool = False):
        from .beats import sense_at, since
        beat = seconds_per_bar / 4
        heard = since(track, "kick", bar, seconds_per_bar)
        self.low, fall = 0.3, 0.22
        if heard is None:
            step = 1 if beat >= 1 / CALM_PER_S else 2                  # a very fast track: every other beat
            ago = ((bar - 1) * 4 / step % 1) * step * beat
        else:
            sense = sense_at(track, bar)
            ago, self.low, fall = heard, 0.45 - 0.4 * sense, 0.28 - 0.16 * sense
        self.silent = steady or ago > 2.2 * beat                       # no kick here: a steady light
        self.now = 0.0 if self.silent else math.exp(-max(0.0, ago - 0.05) / fall)

    def level(self, depth: float = 1.0) -> float:
        low = 1 - (1 - self.low) * depth
        return 0.6 if self.silent else low + (1 - low) * self.now


class _Tempo:
    """The hits of a block with a tempo of its own: one every `bars`, on the beat of the grid."""
    silent = False

    def __init__(self, bars: float, bar: float, seconds_per_bar: float):
        gone = ((bar - 1) / bars + 1e-6) % 1
        self.low, self.now = 0.1, math.exp(-gone * bars * seconds_per_bar / min(0.28, 0.35 * bars * seconds_per_bar))

    def level(self, depth: float = 1.0) -> float:
        low = 1 - (1 - self.low) * depth
        return low + (1 - low) * self.now


def _strip_bars(seconds_per_bar: float) -> int:
    """How many bars a strip keeps its colour in this tempo."""
    return STRIP_BARS if STRIP_BARS * seconds_per_bar >= HOLD_S else SLOW_BARS


def _wide(colours: list[tuple]) -> list[tuple]:
    """Colours so alike that nobody would see them change get a neighbour a little further along the rainbow."""
    hues = [colorsys.rgb_to_hsv(*c) for c in colours]
    if any(sat <= 0.1 for _, sat, _ in hues) or any(abs((h - hues[0][0] + 0.5) % 1 - 0.5) > 0.12 for h, _, _ in hues):
        return colours
    hue, sat, top = hues[0]
    return [colours[0], colorsys.hsv_to_rgb((hue + 0.16) % 1, sat, top)]


def _slow(look: str, group: str, n: int, bar: float, start: float, c: list[tuple], hold: int = SLOW_BARS, tempo: float | None = None) -> list[tuple]:
    """The strips and the monitor lamp: (colour, level) of each. A tempo quicker than they can follow is their quickest."""
    if tempo:
        hold = max(hold, tempo)
    turn, out = math.floor((bar - 1) / hold), []
    for i in range(n):
        i += group == "back"
        if look == "dark":
            out.append((c[0], 0.0))
        elif look == "hit":
            out.append((c[i % len(c)], math.exp(-((bar - start) % hold if tempo else bar - start) * 2)))
        elif look == "rainbow":
            out.append((_hue(bar / (4 * hold if tempo else 16) + i / 3), 0.9))
        elif look == "color":
            out.append((c[i % len(c)], 1.0))
        elif look == "drift":
            out.append((_along(c, bar / (2 * hold) + i / 2), 0.8))
        else:
            out.append((c[(turn + i) % len(c)], 0.9))
    return out


def _quick(look: str, group: str, n: int, bar: float, start: float, end: float, c: list[tuple], beat: _Beat, tempo: float | None = None) -> list[tuple]:
    """The spots, or one of the wall lamps: (colour, level) of each."""
    beats, out = (bar - 1) * 4, []
    steps = (bar - 1) / tempo if tempo else beats            # what a swap and a pulse count
    whole = math.floor(steps + 1e-6)
    wall = {"hexa": 0, "glide": 1}.get(group)
    for i in range(n):
        x = i / n if wall is None else wall / 2
        i = i if wall is None else wall
        if look == "dark":
            out.append((c[0], 0.0))
        elif look == "hit":
            since = (bar - start) / tempo if tempo else 0.0            # with a tempo it flashes again and again
            w = math.exp(-(since + 1e-6) % 1 * 4) if tempo else math.exp(-(bar - start) * 5)
            i += math.floor(since + 1e-6)
            out.append((_mix(c[i % len(c)], (1.0, 1.0, 1.0), 0.6 * w), w))
        elif look == "color":
            out.append((c[i % len(c)], 1.0))
        elif look == "rainbow":
            out.append((_hue(x + (steps if tempo else bar / 4)), 1.0))
        elif look == "drift":
            out.append((_along(c, (steps if tempo else bar / 8) + x), 0.75 + 0.25 * math.sin(2 * math.pi * ((steps / 2 if tempo else bar / 4) + x))))
        elif look == "swap":
            out.append((c[(i + whole) % len(c)], beat.level(0.6)))
        elif look == "pulse":
            mine = wall is None or whole % 2 == wall                   # Hexa and Glide take turns
            out.append((c[((whole if tempo else whole // 4) + (wall or 0)) % len(c)], beat.level() if mine else beat.low))
        else:                                                          # a wave along the spots; the walls answer it
            if look == "rush":
                done, all_of_it = (bar - start) * 4, max(1.0, (end - start) * 4)
                phase = 0.25 * done + 0.375 * done * done / all_of_it       # from once in a bar to once in a beat
            else:
                phase = steps if tempo else beats / 4
            away = (phase - x + 0.5) % 1 - 0.5
            crest = max(0.0, math.cos(2 * math.pi * away)) ** 3
            out.append((c[round(phase - x - away) % len(c)], 0.12 + 0.88 * crest))
    return out


class HomeShow:
    """What the home lamps show at a bar of a show, besides following the stage. `lamps`: home.lights of the settings, in order."""

    def __init__(self, lamps: list[dict], rig):
        self.rig = rig
        self.stage_keys = {key for key, fixture in rig.fixtures.items() if fixture.kind in ("head", "par", "par_uv", "cob")}
        self.groups = {g: [l["key"] for l in lamps if l["kind"] == kind] for g, kind in GROUPS.items()}
        self.units: dict[str, list[list[str]]] = {g: [] for g in GROUPS}      # lamps that look like one count as one
        for group, kind in GROUPS.items():
            seen: dict[str, list] = {}
            for lamp in lamps:
                if lamp["kind"] == kind:
                    seen.setdefault(lamp.get("as_one") or lamp["key"], []).append(lamp["key"])
            self.units[group] = list(seen.values())
        self.kept: dict[tuple, tuple] = {}

    def _palette(self, show: Show, bar: float, now: float | None) -> list[tuple]:
        """The show's colours; while it plays they are kept for a second (reading them renders the show a few times)."""
        if now is None:
            return palette(show, self.rig, bar)
        section = next((s["start_bar"] for s in show.track.get("sections") or [] if s["start_bar"] <= bar < s["end_bar"]), 0)
        key = (id(show), math.floor((bar - 1) / WINDOW_BARS), section)
        found = self.kept.get(key)
        if found is None or not 0 <= now - found[0] < 1.0:
            self.kept = {k: v for k, v in self.kept.items() if 0 <= now - v[0] < 1.0}
            found = self.kept[key] = (now, palette(show, self.rig, bar))
        return found[1]

    def shine(self, show: Show, bar: float, *, now: float | None = None, mix: dict | None = None, extra=(),
              colours: list[tuple] | None = None) -> dict[str, tuple]:
        """lamp -> (r, g, b) of the lamps that have a part of their own at this bar; the others follow the stage.
        `mix`: the live mixer, `extra`: keys being tried in the editor, `colours`: the operator's instead of the show's."""
        from .engine import _end, _fade_levels, _muted, fade_level, fades_home
        if not any(self.groups.values()) or not isinstance(show.track, dict):
            return {}
        track, mix, seconds_per_bar = _home_track(show.track), mix or {}, show.grid.seconds_per_bar
        here = sorted(((i.start_bar, n, i) for n, i in enumerate(show.items)
                       if i.effect in ("home", "blackout", "fade", "strobe") and i.start_bar <= bar < _end(i, show.grid)
                       and not _muted(show, i) and "director_scope" not in i.params), key=lambda r: r[:2])
        effects = {i.effect for _, _, i in here}
        if "blackout" in effects or any(i.effect == "blackout" for i in extra):
            return {key: (0.0, 0.0, 0.0) for keys in self.groups.values() for key in keys}
        blocks: dict[str, Item] = {g: i for _, _, i in here if i.effect == "home" for g in i.params["lamps"]}     # a later start wins
        sections, at = track.get("sections") or [], max(1.0, bar)
        number = next((n for n, s in enumerate(sections) if s["start_bar"] <= at < s["end_bar"]), None) if on(track) else None
        if number is None and not blocks:
            return {}
        staged = number is not None and track.get("staged_dynamics") is True
        theirs = colours or self._palette(show, at, now)
        if staged and not theirs:
            theirs = STAGED_COLOURS
        beat = _Beat(track, bar, seconds_per_bar, steady="strobe" in effects)
        hold = _strip_bars(seconds_per_bar)
        out: dict[str, tuple] = {}

        def paint(groups, look, start, end, c, level, slow_bar=bar, tempo=None):
            hits = _Tempo(tempo, bar, seconds_per_bar) if tempo else beat
            for group in groups:
                keys = self.units[group]
                done = _quick(look, group, len(keys), bar, start, end, c, hits, tempo) if group in QUICK \
                    else _slow(look, group, len(keys), slow_bar, start, c, hold if group == "strips" else SLOW_BARS, tempo)
                for unit, (rgb, l) in zip(keys, done):
                    out.update(dict.fromkeys(unit, tuple(FULL * level * l * v for v in rgb)))
        fades = [i for _, _, i in here if i.effect == "fade"]
        dimmed = next((fade_level(i, bar) for i in reversed(fades) if fades_home(i)), None)     # a "Jasność" block over them too
        everyone = max(mix.get(g, 1.0) for g in ("heads", "pars", "cob"))        # all the lamps turned down: these too
        if number is not None and theirs:
            free = [g for g in GROUPS if g not in blocks]
            section = sections[number]
            level = self._auto(track, section, at) * mix.get("auto", 1.0) * everyone
            if dimmed is not None:
                level *= dimmed
            elif fades:                                # only some of the stage goes down: they follow it by that much
                faded = _fade_levels([i for i in fades if i.params.get("home") is not False], bar)
                level *= sum(faded.get(k, 1.0) for k in (*PARS, *HEADS)) / len((*PARS, *HEADS))
            start, end, look = _idea(track, number, at)
            gains = self._staged_home(show, section, bar) if staged else {"strips": 1.0}
            if staged:
                # Returning zero prevents HomeLights from filling intentionally unused lamps with stage colour.
                enabled = [g for g in free if gains.get(g, 0.0) > 0.0]
                out.update({k: (0.0, 0.0, 0.0) for g in free if g not in enabled for k in self.groups[g]})
                c = _pair(theirs)
                for group in enabled:
                    if group != "strips":
                        idea = "wave" if group == "spots" and section["kind"] == "intro" else look
                        paint([group], idea, start, end, c, level * gains[group])
            else:
                enabled = free
                paint([g for g in free if g != "strips"], look, start, end, _pair(theirs), level)
            if "strips" in enabled:
                low = self._low_from(sections, number, at, hold)       # one colour while low: a change there would make the drop late
                c = _pair(theirs if low is None else colours or self._palette(show, low, now) or theirs)
                paint(["strips"], look, start, end, _wide(c) if section["kind"] == "intro" else c,
                      level * gains["strips"] * (1.0 if low is None else BEFORE_DROP), bar if low is None else low)
            self._accents(track, section, bar, seconds_per_bar, enabled, level, out)
        for group, item in blocks.items():
            p = item.params
            c = [color(v) for v in p["colors"]] if p.get("colors") else _pair(theirs or SPARE)
            strength = curve.level(item, bar)
            paint([group], p["look"], item.start_bar - p.get("skip", 0.0), item.end_bar, c,
                  p.get("level", 1.0) * mix.get("manual", 1.0) * everyone * (1.0 if strength is None else strength)
                  * (1.0 if dimmed is None else dimmed), tempo=p.get("tempo"))
        return out

    def _staged_home(self, show: Show, section: dict, bar: float) -> dict[str, float]:
        from .director import scope_at
        from .engine import _muted

        at = max(1.0, bar)
        gains = _staged_gains(section, at)
        explicit = next((groups for a, b, groups in reversed(show.track.get("staged_home", ())) if a <= at < b), None)
        if explicit is not None:
            return {g: gains.get(g, 1.0) for g in explicit if g in GROUPS}
        def covers_stage(item):
            scoped = scope_at(item, at)
            return scoped is None or self.stage_keys <= scoped

        active = (item for item in show.items if item.effect == "stage_scene" and item.start_bar <= at < item.end_bar
                  and not _muted(show, item) and covers_stage(item))
        item = max(active, key=lambda x: (x.layer != "auto", x.start_bar), default=None)
        if item is not None:
            if "home_groups" in item.params:
                return {g: gains.get(g, 1.0) for g in item.params["home_groups"] if g in GROUPS}
            if item.params.get("pattern") in ("dark", "heads", "laser"):
                return {}
        return gains

    @staticmethod
    def _low_from(sections: list[dict], number: int, bar: float, bars: int) -> float | None:
        """The bar from which the strips wait, low, for the drop after this section; None: not now."""
        here, after = sections[number], sections[number + 1] if number + 1 < len(sections) else None
        if not after or after["kind"] != "drop" or here["kind"] == "drop":
            return None
        low = max(here["start_bar"], after["start_bar"] - bars)
        return low if bar >= low else None

    @staticmethod
    def _auto(track: dict, section: dict, bar: float) -> float:
        _, _, a, b = AUTO.get(section["kind"], AUTO["groove"])
        level = a + (b - a) * min(1.0, (bar - section["start_bar"]) / max(1, section["end_bar"] - section["start_bar"]))
        from .engine import contrast_gamma
        spec = _style(track, bar)
        return level ** contrast_gamma(track) * (spec["level"] if spec else 1.0)

    def _accents(self, track, section, bar, seconds_per_bar, free, level, out) -> None:
        """The entrance of a drop, and the dark where the music stops (the strips are too slow for either)."""
        from .beats import dark
        gone = dark(track, bar, seconds_per_bar)
        since = (bar - section["start_bar"]) * 4
        for group in QUICK:
            if group not in free:
                continue
            for key in self.groups[group]:
                if gone:
                    out[key] = (0.0, 0.0, 0.0)
                elif section["kind"] == "drop" and 0 <= since < 4:         # all at once and white, then the colours
                    out[key] = _mix(out[key], (FULL * level,) * 3, math.exp(-since * 1.2))
