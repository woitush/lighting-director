"""What a connected model is told, and how its words are checked: the guide, the vocabulary and every effect's parameters."""

from __future__ import annotations

import colorsys
import copy
import re

from .effects import COBS, HEADS, PARS
from .home_show import GROUPS as HOME_LAMPS, LOOKS, MAX_COLORS, problem as home_problem
from .moves import CYCLES, MOTIONS, PHASES, POSITIONS, SIZES
from .palettes import PALETTES
from .settings import HOME, keys
from .show import STROBE_MAX_HZ, STROBE_MAX_SECONDS, STROBE_MIN_GAP_BARS

LAMPS = {"pars": PARS, "heads": HEADS, "cobs": COBS}
LANES = {"fade": "Jasność", "home": "Dom", "uv": "UV i dym"}          # the others: "Agent"

_COUNTS = {"colour PARs": len(PARS), "of them with UV": len(keys("par_uv")), "moving heads": len(HEADS), "white COBs": len(COBS), "lamps around the room": len(HOME["lights"])}
OUR_LAMPS = ", ".join(f"{number} {name}" for name, number in _COUNTS.items() if number)          # what the settings file has

GUIDE = """You propose light shows for a DJ. You only write proposals; the DJ previews and accepts them. Never call a show finished or accepted. `note` is one sentence in plain Polish: what changed and why.

GOAL: tension. Quiet parts dark and slow, builds rising, a held breath, then a drop that is clearly brighter and livelier; one strongest moment per track. A show that blinks the same all the way through has failed. More contrast, and not the same thing over and over.

ORDER OF WORK
1. `describe_track`. Read `sections`, `parts_from_bass`, `bass_per_bar`, `loudness_per_bar` and `warnings`. `sections_from`: "manual" = they set them, leave them; "vdj" = markers, "bass" = heard, "pattern" = guessed, "saved" = came with their saved show: these you may correct.
   Then read what it sounds like: `singing`, `sounds` and `same_music_as`, `melody_per_4_bars`, `key`.
2. Get the sections right first; everything else follows from them. A drop is where the bass comes back after a break, to at least about 65% of the loudest part. The first bass after the intro is groove. Little bass with rising loudness is a build, not a quiet part. A long "groove" often hides a second break and drop. Sections cover the whole track without gaps; `end_bar` is the first bar after.
3. Then the style, then loops (`loop_starts` says where one can be changed), then a few items. Few changes with a reason beat many.
4. Read `check` in the answer: `brightness_per_4_bars` should fall in breaks, rise in builds and peak on the last drop; drops should be at least 1.5 times brighter than the quiet part before. If not, raise `contrast` or put a `fade` over the break; do not add flashes. Fix, propose again, stop when `warnings` has nothing new.

RULES
- Their own blocks (`owner_blocks`) and their own sections stay as they are; no item may overlap their blocks, whatever its effect.
- No loop on two drops in a row; keep the strongest for the last drop.
- Accents are short: a hit lasts 0.25 bar or less. Strobe: at most 2 s, then 8 bars without; many quick hits count as a strobe. Most drops already have a strobe and a hit (`automatic_strobes`).
- Smoke is only for their own hand. Lasers come by themselves on drops, in looks they approved. Do not look for a way around this.
- Every proposal starts from their current show and replaces your previous proposal: send everything again.

STYLES: "mój" is made of their own patterns and is their default; changing a loop there replaces their pattern. A track may change character: use `style_blocks`.
Their patterns are named "Twój: ..."; they come only with the style and cannot be picked in `loops`.
LAMPS: @LAMPS. Moving heads have the colours of their wheel and need about 4 s from dark for a big turn; UV is good in a dark break. The lamps around the room (Hue, Govee, LED strips) follow the sections by themselves; strips change at most every 3 s, and two halves of one ceiling strip always act as one.

MINUTES: they speak in minutes, not bars. Wherever a bar goes you may write "1:32" (time in their file); `placed` says which bar it became, and every section has its `time`. Their ear is a second or two off: if the bass returns or a section starts within 4 bars, they mean that. Give them minutes in your answer.
FILM: if they give a link to a film to follow, read `guide` with topic "film" first.

LISTENING
- Where somebody sings, the voice leads: steady, wide light, slow moves, no strobe or hits on the words; accents where the voice stops. One hit on the first beat of a drop is fine even then.
- "moving melody": let the movement follow (wave, circle). "held chords": slow colours. "hardly any melody": the rhythm leads, patterns with a beat.
- `same_music_as`: the theme comes back. Keep its colours so it is recognised, but bigger or moving differently; never a copy.
- A minor `key` usually asks for colder, darker colours, a major one for warmer; the genre and their own colours come first.
- `singing` was right in 99 and 94 of 100 bars on two test tracks. A synth that plays like a voice can be taken for one; speech and short shouts may be missed.

You do not know the words of the song nor what it is about, and you cannot see the room. Say in your answer what you checked in numbers, what you guessed, and which moments they should look at first.""".replace("@LAMPS", OUR_LAMPS)

FILM = """A SHOW AFTER A FILM. The film shows how the light should feel; the music and the minutes are those of their file. The program cannot open films: you need a browser. If you have none, say so and ask for a few screenshots and minutes. Never describe a moment you did not see.

1. THE TRACK. Find it with `list_tracks`, read `describe_track`. Not in their library: stop and tell them, they must add it in VirtualDJ first.
2. THE FILM. Look at the whole of it in steps of 2-3 s: where it is dark, where it opens, which colours. Then closely at the moments they named, at every drop and at the bars before it: pictures 0.1-0.25 s apart show the pace and the direction of the movement.
3. THE MATCH. Film minutes are not file minutes. Same length within 2 s: probably the same version, still check one drop. Otherwise find one certain moment in both (the drop): shift = file time - film time, and check it on a second moment. In a DJ set the track may play faster or start in the middle: two moments give the scale. If they do not fit, say so and follow the parts (break, build, drop), not the minutes. The bass finds the place more surely than the light: a film often stays dark while the bass is already back. Minutes they give next to a link are the film's, unless they say otherwise.
4. NOTES, one line per part: file time | how bright against the film's brightest moment | colours | who leads (beams, walls, floor) | the movement and its pace in beats | what happens on the drop.
5. TRANSLATE. There are @LAMPS, no screens. Take the feeling, not the picture:
 - brightness from part to part: sections, `contrast`, `fade`. This matters most.
 - colours: `palette` with the `colors` you saw, or a loop with those colours; at most 2-3 at a time. Give the room lamps the same with `home` and `colors`: left alone they add a neighbouring colour (violet to blue, yellow to red).
 - sweeping beams: `move` wave or circle; crossing or fan-shaped: its position; standing still: motion stop. Cycle = the bars one sweep takes.
 - patterns running over screens: PAR loops that chase or alternate, `home` wave on the room lamps.
 - white audience lights: `hit` on cobs. Black just before the drop: `blackout`, at most 2 bars.
 - fast flashing: `strobe` within the limits, never many hits.
 - lasers come by themselves on drops, smoke is for their own hand: only tell them where the film has them.
6. PROPOSE, read `check`, correct. Where the film holds the light back although the bass returns, follow the film and tell them which minute it is.

IN YOUR ANSWER: a short table film minute | their minute | what they will see; then what could not be carried over; then what you guessed. `note` says which film it follows. If they correct something ("later", "more red"), change only that and send everything again.""".replace("@LAMPS", OUR_LAMPS)

STYLES = {
    "bigroom": "EDM, trance, festival: calm intro, hard drops, strobe just before them",
    "techno": "darker, colder colours, hard drops, strobe",
    "disco": "warm colours, funk, house, older hits; no strobe",
    "mój": "the owner's own patterns, learned from their shows; their default",
}

_LEVEL = "0-1"
EFFECTS = {
    "hit": {"about": "a short flash of the chosen lamps over whatever plays", "required": {"fixtures": "lamps or groups: pars, heads, cobs"},
            "optional": {"color": "#rrggbb, default white (COBs are white only)", "level": f"{_LEVEL}, default 1"}, "example": {"fixtures": ["cobs"]}},
    "strobe": {"about": "a real strobe; most drops already have one", "required": {"fixtures": "lamps or groups"},
               "optional": {"hz": f"up to {STROBE_MAX_HZ:g}, default 10", "color": "#rrggbb", "level": _LEVEL}, "example": {"fixtures": ["pars", "cobs"]}},
    "move": {"about": "where the heads point and how they move; colours and brightness stay the show's", "required": {"position": list(POSITIONS)},
             "optional": {"motion": list(MOTIONS), "cycle": f"bars per movement: {list(CYCLES)}, default 2", "phase": list(PHASES), "size": list(SIZES)},
             "example": {"position": "fan", "motion": "wave", "cycle": 4}},
    "palette": {"about": "other colours; movement and brightness stay the show's", "required": {"palette": list(PALETTES)},
                "optional": {"colors": "instead of a palette: 1-6 of your own #rrggbb, dealt over the lamps in turn (heads take the nearest of their 8)",
                             "target": "all, pars or heads"}, "example": {"palette": "Ice Blue"}},
    "blackout": {"about": "everything dark, at most 2 bars; strongest just before a drop", "required": {}, "optional": {}, "example": {}},
    "fade": {"about": "scales the brightness of what plays; full again right after the block", "required": {"from": _LEVEL, "to": _LEVEL},
             "optional": {"groups": "heads, pars, cob; default all"}, "example": {"from": 0.5, "to": 0.3}},
    "uv": {"about": "the PARs with UV glow in it", "required": {}, "optional": {"level": f"{_LEVEL}, default 1"}, "example": {"level": 0.8}},
    "home": {"about": "Hue, Hexa, Glide and strips do this instead of what they do by themselves", "required": {"look": LOOKS},
             "optional": {"lamps": f"{list(HOME_LAMPS)}, default all", "colors": f"up to {MAX_COLORS} #rrggbb, default the show's", "level": _LEVEL},
             "example": {"look": "wave"}},
}
_MOVE = {"motion": "stop", "cycle": 2, "step": False, "phase": "together", "size": "medium", "level": 0.9, "color": "#ffffff", "only": ["target"]}
BLACKOUT_BARS = 2


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def params(effect: str, given: dict) -> dict:
    """The model's parameters, checked and completed. ValueError says what is wrong and what is allowed."""
    about = EFFECTS[effect]
    given = copy.deepcopy(given)
    allowed = {**about["required"], **about["optional"]}
    internal = {"only", "par_colors", "head_colors", "par_level", "head_level", "step", "level", "color"} if effect in ("move", "palette") else set()
    if unknown := sorted(set(given) - set(allowed) - internal):
        raise ValueError(f"{effect}: unknown parameter {', '.join(unknown)}; allowed: {', '.join(allowed) or 'none'}")
    if missing := [k for k in about["required"] if k not in given and not (effect == "palette" and ("par_colors" in given or "colors" in given))]:
        raise ValueError(f"{effect}: {', '.join(missing)} is required, for example {about['example']}")
    if "fixtures" in given:
        lamps = given["fixtures"] if isinstance(given["fixtures"], list) else [given["fixtures"]]
        keys = [k for lamp in lamps for k in LAMPS.get(lamp, (lamp,))]
        known = [*PARS, *HEADS, *COBS]
        if not keys or (wrong := [str(k) for k in keys if k not in known]):
            raise ValueError(f"{effect}: fixtures cannot be {', '.join(wrong) if keys else 'empty'}; allowed: pars, heads, cobs, {', '.join(known)}")
        given["fixtures"] = list(dict.fromkeys(keys))
    for name in ("level", "from", "to"):
        if name in given and not (_number(given[name]) and 0 <= given[name] <= 1):
            raise ValueError(f"{effect}: {name} is a number from 0 to 1, not {given[name]!r}")
    if "color" in given and not (isinstance(given["color"], str) and re.fullmatch(r"#[0-9a-fA-F]{6}", given["color"])):
        raise ValueError(f"{effect}: color is written #rrggbb, not {given['color']!r}")
    if effect == "strobe":
        given.setdefault("hz", 10.0)
        if not (_number(given["hz"]) and 0 < given["hz"] <= STROBE_MAX_HZ):
            raise ValueError(f"strobe: hz from 1 to {STROBE_MAX_HZ:g}")
    if effect == "move":
        for name, choices in (("position", POSITIONS), ("motion", MOTIONS), ("phase", PHASES), ("size", tuple(SIZES)), ("cycle", CYCLES)):
            if name in given and given[name] not in choices:
                raise ValueError(f"move: {name} is one of {', '.join(map(str, choices))}, not {given[name]!r}")
        given = _MOVE | given
    if effect == "palette" and "colors" in given:
        own = given["colors"]
        if not (isinstance(own, list) and 1 <= len(own) <= 6 and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in own)):
            raise ValueError(f"palette: colors is a list of 1-6 colours written #rrggbb, not {own!r}")
        if given.get("target", "all") not in ("all", "pars", "heads"):
            raise ValueError("palette: target is all, pars or heads")
        given = {"only": ["color"], "par_level": 1.0, "head_level": 1.0} | given | {
            "par_colors": [own[n % len(own)] for n in range(len(PARS))], "head_colors": [own[n % len(own)] for n in range(len(HEADS))]}
        given.pop("palette", None)
    if effect == "palette" and "par_colors" not in given:
        if given["palette"] not in PALETTES:
            raise ValueError(f"palette: palette is one of {', '.join(PALETTES)}, not {given['palette']!r}")
        if given.get("target", "all") not in ("all", "pars", "heads"):
            raise ValueError("palette: target is all, pars or heads")
        given = copy.deepcopy(PALETTES[given["palette"]]) | {"only": ["color"]} | given
    if effect == "fade":
        given.setdefault("groups", ["heads", "pars", "cob"])
    if effect == "home":
        given = {"lamps": list(HOME_LAMPS), "level": 1.0} | given
        if wrong := home_problem(given):
            raise ValueError(f"home: {wrong}")
    return given


def _hue(value: str) -> str:
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return colour_name((r, g, b))


def colour_name(rgb) -> str:
    hue, sat, top = colorsys.rgb_to_hsv(*rgb)
    if sat < 0.35:
        return "white"
    names = ((0.03, "red"), (0.12, "orange"), (0.19, "yellow"), (0.45, "green"), (0.56, "cyan"), (0.72, "blue"), (0.8, "violet"), (0.95, "pink"), (1.01, "red"))
    return next(name for edge, name in names if hue < edge)


def _loop(loop: dict, bank: str, rig=None) -> dict:
    heads = loop["heads"]
    colours = [c for name in (loop["palette"], loop.get("palette_b")) if name for c in (*PALETTES[name]["par_colors"], *PALETTES[name]["head_colors"])]
    return {"name": loop["name"], "colours": list(dict.fromkeys(_hue(c) for c in colours)), "pars": loop["pars"],
            "heads": f"{heads.get('position')}, {heads.get('motion')}, one movement in {heads.get('cycle')} bars",
            "energy": {"dynamic": 5, "upbeat": 4, "random": 3, "smooth": 1}.get(bank, 3)} | ({"brightness": _bright(loop, rig)} if rig else {})


def _bright(loop: dict, rig) -> int:
    """Average light of the pattern by itself (0-100), over four bars off the beat."""
    from .autoloops import render_autoloop
    frames = [render_autoloop(loop | {"strobe": "off"}, rig, 1 + n * 0.21, 0.0) for n in range(20)]
    keys = [*PARS, *HEADS, *COBS]
    return round(100 * sum(f[k].intensity for f in frames for k in keys) / len(frames) / len(keys))


def vocabulary(bank: dict, styles: list[str], rig=None) -> dict:
    from .analysis import KINDS
    from .presets import everything
    presets = everything()

    def style(name: str) -> str:
        spec = presets.get(name)
        if name in STYLES or not spec:
            return STYLES.get(name, "")
        return f"the owner's preset: {spec['base']} patterns, brightness {spec['level']:g}, changes {spec['blink']}, " \
               f"{'with' if spec['strobe'] else 'no'} strobe"
    return {
        "read_first": "the `guide` tool", "styles": {name: style(name) for name in styles}, "section_kinds": list(KINDS),
        "effects": EFFECTS, "fixtures": {k: list(v) for k, v in LAMPS.items()},
        "loops": {name: [_loop(l, name, rig) for l in loops if l] for name, loops in bank.items()},
        "about_loops": "energy 1 (calm) to 5 (hard); brightness 0-100 is measured; pars: how the PARs change (static, breathe: calm; pulse, chase, alternate, sparkle: on the beat). "
                       "loops=[{start_bar, loop}] changes the automatic block that starts there; with end_bar all that start before it",
        "contrast": "0-1, 0.5 is usual: how much darker quiet moments of the automation are; drops stay full",
        "rules": {"strobe_max_seconds": STROBE_MAX_SECONDS, "strobe_min_gap_bars": STROBE_MIN_GAP_BARS, "blackout_max_bars": BLACKOUT_BARS,
                  "smoke_and_lasers": "closed to you; lasers come by themselves on drops"},
        "time": "bars of the track: bar 1 = first beat of the beat grid, 4 beats per bar, fractions allowed (64.75 = the last beat before bar 65); or a time of their file, m:ss",
    }
