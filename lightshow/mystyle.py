"""The style "mój": automation built from the owner's own light.

`learn` reads the shows brought over from SoundSwitch (fragments) and finds the short patterns that repeat in them,
separately for each kind of section, and where the heads pointed. It writes them into one new file,
shows/fragmenty/moj-styl-<n>.json; older files stay, because saved shows keep playing from the one they were made with.
`compose` builds a show from it: ordinary automatic autoloop blocks whose light is one of these patterns, looped.
"""

from __future__ import annotations

from bisect import bisect_right
import json
import random
import re

from . import fragments
from .analysis import KINDS, Section, track_slug
from .effects import COBS, PARS, color
from .flicker import CALM_PER_S, _room, flashes, runs
from .grid import Grid
from .show import STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS, Item, Show

NAME = "mój"
_FILE = re.compile(r"^moj-styl-(\d+)$")
LENGTHS = (1, 2, 4, 8)       # bars a pattern may take before it repeats
SAMPLES = 32                 # looks per bar when comparing
SAME = 0.05                  # mean difference of two bars that count as the same
MOVES = 0.08                 # a pattern that changes at least this much is not just steady light
DARK = 0.12                  # darker patterns only make sense with the song they were made for
LIVELY = 1.0                 # a drop's pattern changes at least this much in a bar
FINALES = 8                  # the last drop gets one of this many strongest patterns
TEMPOS = range(60, 221, 5)
ENOUGH = 4                   # fewer patterns than this in a kind of section: a preset borrows from the others
BLOCK_BARS = {"groove": 8, "drop": 8, "build": 8}              # the calm parts change every 16
HIT_BARS = 0.25
BURST_S = 0.6                # around fast flashes of a pattern the automation adds no hits of its own
STEADY_HEADS = {"position": "center", "motion": "circle", "cycle": 2}


def newest() -> str | None:
    """The id of the latest learned style, or None before anything was learned."""
    try:
        found = [(int(m[1]), f.stem) for f in fragments.FOLDER.glob("moj-styl-*.json") if (m := _FILE.match(f.stem))]
    except OSError:
        return None
    return max(found)[1] if found else None


# ---- playing a pattern

def paint(phrase: dict, frame: dict, bars_in: float, level: float = 1.0) -> bool:
    """The pattern's light `bars_in` bars into its block; False when its file is gone."""
    data = fragments.load(phrase.get("fragment"))
    if data is None:
        return False
    bar = phrase["start"] + (bars_in + phrase.get("skip", 0)) % phrase["bars"]    # skip: its beginning was cut off
    for key, lamp in data["lamps"].items():
        if key in frame:
            frame[key].intensity = level * fragments.level_at(lamp, bar)
            frame[key].color = fragments.color_at(lamp, bar)
    return True


_checked: dict[tuple, str | None] = {}


def problem(phrase: dict, seconds_per_bar: float) -> str | None:
    """Why this pattern may not play at this tempo: no file, or looped it would flash like an endless strobe."""
    try:
        name, start, bars = phrase["fragment"], float(phrase["start"]), float(phrase["bars"])
    except (KeyError, TypeError, ValueError):
        return "zły opis wzoru"
    if not 0.25 <= bars <= 64 or not 1 <= start < 1e6:
        return "zły opis wzoru"
    data = fragments.load(name)
    if data is None:
        return f"nie ma pliku „{name}”"
    key = (str(fragments.FOLDER), name, start, bars, round(seconds_per_bar, 3))
    if key not in _checked:
        if len(_checked) > 5000:
            _checked.clear()
        cut = {k: _cut(lamp, start, bars) for k, lamp in data["lamps"].items()}
        _checked[key] = "miga szybciej, niż wolno" if _flashing(cut, bars, seconds_per_bar) else None
    return _checked[key]


_bursts: dict[tuple, list] = {}


def in_burst(phrase: dict, bars_in: float, seconds_per_bar: float) -> bool:
    """Is the pattern itself just flashing the room quickly (or about to, or done a moment ago)? The hits the automation
    hears stay out of it then: together they would flash too fast."""
    key = (str(fragments.FOLDER), phrase.get("fragment"), phrase.get("start"), phrase.get("bars"), round(seconds_per_bar, 3))
    if key not in _bursts:
        data, found = fragments.load(phrase.get("fragment")), []
        if data is not None:
            cut = {k: _cut(lamp, phrase["start"], phrase["bars"]) for k, lamp in data["lamps"].items()}
            three = {k: {"level": [[t + n * phrase["bars"], v] for n in range(3) for t, v in lamp["level"]]} for k, lamp in cut.items()}
            if any(lamp["level"] for lamp in three.values()):
                near = BURST_S / seconds_per_bar
                found = [(a - near, b + near) for a, b in flashes(*_room(three, seconds_per_bar))
                         if (b - a) * seconds_per_bar < 1 / CALM_PER_S]
        if len(_bursts) > 1000:
            _bursts.clear()
        _bursts[key] = found
    at = (bars_in + phrase.get("skip", 0)) % phrase["bars"] + phrase["bars"] + 1.0      # the middle one of the three
    return any(a <= at <= b for a, b in _bursts[key])


def _flashing(lamps: dict, bars: float, seconds_per_bar: float) -> bool:
    """Whether the looped pattern has fast flashing. It comes back sooner than the gap a strobe needs, so not even
    a short burst may be in it."""
    turns = max(2, int(3 * STROBE_MAX_SECONDS / (bars * seconds_per_bar)) + 1)
    looped = {k: {"level": [[t + n * bars, v] for n in range(turns) for t, v in lamp["level"]]} for k, lamp in lamps.items()}
    return bool(runs(flashes(*_room(looped, seconds_per_bar)), seconds_per_bar))


def _max_bpm(lamps: dict, bars: float) -> int:
    """The fastest tempo of TEMPOS the pattern may play at (0: none); worked out when learning, so a show is made at once."""
    low, high = 0, len(TEMPOS)
    while low < high:
        middle = (low + high) // 2
        if _flashing(lamps, bars, 240 / TEMPOS[middle]):
            high = middle
        else:
            low = middle + 1
    return TEMPOS[low - 1] if low else 0


def _cut(lamp: dict, start: float, bars: float, to: float = 1.0) -> dict:
    """The lamp's light from bar `start` for `bars`, moved so that it begins at bar `to`."""
    tiny, end, by = 1e-6, start + bars, to - start
    inside = [p for p in lamp["level"] if start < p[0] < end]
    level = [[start, fragments.level_at(lamp, start + tiny)], *inside, [end, fragments.level_at(lamp, end - tiny)]]
    hexa = lambda c: "#" + "".join(f"{round(255 * v):02x}" for v in c)
    colors = [[max(a, start) + by, min(b, end) + by, hexa(fragments.color_at(lamp, max(a, start) + tiny)), hexa(fragments.color_at(lamp, min(b, end) - tiny))]
              for a, b, _, _ in lamp["color"] if a < end and b > start]
    k = bisect_right(lamp["from"], start)
    if k and lamp["color"][k - 1][1] <= start:             # the last colour stays until the next one
        shade = hexa(color(lamp["color"][k - 1][3]))
        colors.insert(0, [to, min([c[0] for c in colors] or [end + by]), shade, shade])
    return {"level": [[round(t + by, 5), round(v, 4)] for t, v in level],
            "color": [[round(a, 5), round(b, 5), x, y] for a, b, x, y in colors if b > a]}


# ---- learning

def patterns(data: dict, sections: list[dict]) -> list[dict]:
    """The repeating patterns of one show: {"kind", "start", "bars", "weight" (bars it lasted), "moving", "level", "busy"
    (how much the light changes in a bar)}. A part where nothing repeats gives its first four bars."""
    import numpy as np
    keys, count = list(data["lamps"]), int(data["bars"])
    bars = [1 + (n + 0.5) / SAMPLES for n in range(count * SAMPLES)]
    light = np.array([[[v * c for c in fragments.color_at(lamp, b)] for b in bars for v in (fragments.level_at(lamp, b),)]
                      for lamp in (data["lamps"][k] for k in keys)]).reshape(len(keys), count, SAMPLES, 3)
    apart = lambda a, b, n: float(np.abs(light[:, a:a + n] - light[:, b:b + n]).max(-1).mean())
    out: list[dict] = []

    def add(kind: str, at: int, length: int, lasted: int) -> None:
        piece = light[:, at:at + length].max(-1)
        if piece.mean() > DARK:
            steps = np.abs(np.diff(piece.reshape(len(keys), -1), axis=1)).sum(axis=1).mean() / length
            out.append({"kind": kind, "start": at + 1, "bars": length, "weight": lasted, "moving": bool(piece.std(axis=(1, 2)).max() > MOVES),
                        "level": round(float(piece.mean()), 3), "busy": round(float(steps), 3)})

    for s in sections:
        at, end = int(s["start_bar"]) - 1, min(count, int(s["end_bar"]) - 1)
        first, before = at, len(out)
        while at < end:
            length = next((n for n in LENGTHS if at + 2 * n <= end and apart(at, at + n, n) < SAME), None)
            if length is None:
                at += 1
                continue
            last = at + 2 * length
            while last + length <= end and apart(at, last, length) < SAME:
                last += length
            if last - at >= 4:
                add(s["kind"], at, length, last - at)
            at = last
        if not any(p["moving"] for p in out[before:]) and end - first >= 4:
            add(s["kind"], first, 4, 4)
    return out


def head_habits(shows: list[tuple[list[dict], list[Item]]]) -> dict[str, list]:
    """Per kind of section: [position, motion, bars] of the heads, from the shows where they were really set."""
    found: dict[str, dict] = {k: {} for k in KINDS}
    for sections, items in shows:
        moves = [i for i in items if i.effect == "move" and i.layer == "reczne"]
        if len({i.params.get("position") for i in moves}) < 2:
            continue
        for s in sections:
            for i in moves:
                shared = min(i.end_bar, s["end_bar"]) - max(i.start_bar, s["start_bar"])
                if shared > 0:
                    key = (i.params["position"], i.params.get("motion", "stop"))
                    found[s["kind"]][key] = found[s["kind"]].get(key, 0) + shared
    return {k: [[*key, round(v, 1)] for key, v in sorted(d.items(), key=lambda kv: -kv[1])] for k, d in found.items()}


def learn(shows: list[tuple[str, list[dict], list[Item]]]) -> dict:
    """The learned style from (fragment id, sections, items) of the owner's shows, as the content of its file."""
    lamps: dict[str, dict] = {}
    phrases, at, used = [], 1, []
    for name, sections, _ in shows:
        data = fragments.load(name)
        if data is None:
            continue
        used.append(name)
        for p in patterns(data, sections):
            pieces = {key: _cut(lamp, p["start"], p["bars"], at) for key, lamp in data["lamps"].items()}
            for key, piece in pieces.items():
                whole = lamps.setdefault(key, {"level": [], "color": []})
                whole["level"] += piece["level"]
                whole["color"] += piece["color"]
            phrases.append(p | {"start": at, "max_bpm": _max_bpm(pieces, p["bars"]), "from": name, "title": data["name"], "source_bar": p["start"]})
            at += p["bars"] + 1
    return {"name": "Twój styl", "bars": at, "lamps": lamps, "phrases": phrases, "from": used,
            "heads": head_habits([(sections, items) for _, sections, items in shows])}


def save(style: dict) -> str:
    last = newest()
    name = f"moj-styl-{int(_FILE.match(last)[1]) + 1 if last else 1}"
    fragments.FOLDER.mkdir(parents=True, exist_ok=True)
    target = fragments.FOLDER / f"{name}.json"
    temp = target.with_suffix(".tmp")
    temp.write_text(json.dumps(style, ensure_ascii=False), encoding="utf-8")
    temp.replace(target)
    return name


# ---- building a show

def _title(name: str) -> str:
    """The song's name without the artists and the mix, for a block's label."""
    short = name.split(" - ", 1)[-1].split("(")[0].strip() or name
    return short if len(short) <= 28 else short[:27].rstrip() + "…"


def compose(track_path: str, sections: list[Section], grid: Grid, keep_clear: list | None = None,
            name: str | None = None, without: str | None = None, spec: dict | None = None, label: str | None = None) -> Show:
    """`spec`, `label`: a preset (presets.py) and its name; only what concerns choosing patterns is done here. `without`: leave out the patterns of this show (to check the style against a show it has not seen)."""
    name = name or newest()
    style = fragments.load(name) if name else None
    if style is None:
        raise ValueError("styl „mój” nie jest jeszcze policzony")
    rng, spb = random.Random(track_slug(track_path) + name + (label or "")), grid.seconds_per_bar
    good = [p for p in style["phrases"] if p["from"] != without and grid.bpm <= p["max_bpm"]]
    pools = {k: [p for p in good if p["kind"] == k] for k in KINDS}
    pools["drop"] = [p for p in pools["drop"] if p["busy"] >= LIVELY and p["level"] >= 2 * DARK] or pools["drop"]
    if spec:                                               # its character counts more than the kind of section
        from .presets import BLINK
        low, high = BLINK[spec["blink"]]
        good = [p for p in good if not spec["sources"] or p["from"] in spec["sources"]]
        fits = [p for p in good if low <= p["busy"] <= high]
        if not fits and good:                              # these songs have none like that: the nearest they have
            fits = sorted(good, key=lambda p: max(low - p["busy"], p["busy"] - high))[:ENOUGH]
        same = {k: [p for p in fits if p["kind"] == k] for k in KINDS}
        pools = {k: same[k] if len(same[k]) >= ENOUGH else fits for k in KINDS}
        if spec["blink"] == "any" and pools["drop"]:
            pools["drop"] = [p for p in pools["drop"] if p["busy"] >= LIVELY and p["level"] >= 2 * DARK] or pools["drop"]
        good = fits
    if not good:
        raise ValueError(f"styl „{label or NAME}” nie ma wzoru na to tempo")
    strength = lambda p: min(4.0, p["busy"]) * p["level"]
    drops, times, items, last_strobe = [s for s in sections if s.kind == "drop"], {}, [], -1e9

    def choose(kind: str, source: str | None, final: bool = False) -> dict:
        pool = pools[kind] or good
        if final:                                                                  # the strongest ones for the last drop
            pool = sorted(pool, key=lambda p: (-strength(p), p["start"]))[:FINALES]
        while pool:
            fewest = min(times.get(p["start"], 0) for p in pool)                   # not the same one again too soon
            fresh = [p for p in pool if times.get(p["start"], 0) == fewest]
            fresh = [p for p in fresh if p["from"] == source] or fresh             # one part keeps to one show's colours
            picked = rng.choices(fresh, [min(16, p["weight"]) for p in fresh])[0]
            if problem({"fragment": name, "start": picked["start"], "bars": picked["bars"]}, spb) is None:
                times[picked["start"]] = times.get(picked["start"], 0) + 1
                return picked
            pool = [p for p in pool if p is not picked]                            # max_bpm is an estimate: this tempo is not good
        raise ValueError(f"styl „{label or NAME}” nie ma wzoru na to tempo")

    def heads(kind: str) -> dict:
        habits = style["heads"].get(kind) or []
        look = dict(STEADY_HEADS)
        if habits:
            position, motion, _ = rng.choices(habits, [h[2] for h in habits])[0]
            look |= {"position": position, "motion": motion}
        return look | {"phase": "together", "size": "medium", "step": False}

    for section in sections:
        a, b, kind, source = section.start_bar, section.end_bar, section.kind, None
        start = a
        while start < b:
            end = min(b, start + BLOCK_BARS.get(kind, 16))
            phrase = choose(kind, source, bool(drops) and section is drops[-1] and start == a)
            source = phrase["from"]
            params = {"loop": {"name": f"Twój: {_title(phrase['title'])}", "palette": "Ice Blue", "pars": "static", "pars_level": 0.4,
                               "heads_level": 0.4, "heads": heads(kind), "cob": "off", "strobe": "off",
                               "phrase": {"fragment": name, "start": phrase["start"], "bars": phrase["bars"]}}}
            if kind == "outro":
                params["ramp"] = [1 - 0.75 * (start - a) / (b - a), 1 - 0.75 * (end - a) / (b - a)]
            items.append(Item("auto", "autoloop", start, end, params))
            start = end
        if kind != "drop":
            continue
        items.append(Item("auto", "hit", a, a + HIT_BARS, {"fixtures": [*COBS, *PARS], "color": "#ffffff"}))
        begin = a - min(1.0, (STROBE_MAX_SECONDS - 0.01) / spb)                     # they strobes through the last bar before a drop
        clear = all(begin >= e + STROBE_MIN_GAP_BARS or s >= a + STROBE_MIN_GAP_BARS for s, e in keep_clear or [])
        if begin >= 1 and clear and begin - last_strobe >= STROBE_MIN_GAP_BARS:
            items.append(Item("auto", "strobe", begin, a, {"fixtures": [*PARS, *COBS], "hz": 10.0, "color": "#ffffff"}))
            last_strobe = a
    track = {"path": track_path, "style": label or NAME,
             "sections": [{"kind": s.kind, "start_bar": s.start_bar, "end_bar": s.end_bar} for s in sections]}
    return Show(track=track, grid=grid, items=items)


def main() -> None:
    import sys
    from collections import Counter
    from .agent import Agent, open_library
    sys.stdout.reconfigure(encoding="utf-8")
    agent, shows = Agent(open_library()), []
    for file in sorted(fragments.FOLDER.glob("*.json")):
        if _FILE.match(file.stem):
            continue
        try:
            show = agent.lib.current_show(agent.path(file.stem))
        except ValueError:
            continue
        # an import made again is a file of its own (ss_import): the one the show plays counts
        name = next((n for i in show.items if i.effect == "fragment" and (n := str(i.params.get("fragment"))).startswith(file.stem)), file.stem)
        shows.append((name, show.track["sections"], show.items))
    style = learn(shows)
    print(json.dumps({"style": save(style), "shows": len(style["from"]), "patterns": Counter(p["kind"] for p in style["phrases"]),
                      "moving": Counter(p["kind"] for p in style["phrases"] if p["moving"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
