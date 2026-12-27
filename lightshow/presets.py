"""Presets: styles with a character of their own, made and named by the owner ("spokojny", "ostry meksyk", ...).

A preset starts from a base style and says what to change in it; None or "any" leaves a thing as the base has it:
{"base", "level" 0.2..1, "blink" (how much the light changes), "colors" (1-4 of them, or None), "motion", "cycle",
"position" of the heads, "strobe" and "hit" (before and on a drop), "sources" (for "mój": whose patterns, or None)}.
The owner's presets are in shows/presety.json; a changed built-in one is there too. A show keeps the presets it was
made with (track["presets"]), so changing a preset changes no finished show.
"""

from __future__ import annotations

import json
import os
import re

from . import fragments
from .moves import CYCLES, MOTIONS, POSITIONS

BASES = ("mój", "bigroom", "techno", "disco")
BLINK = {"any": (0.0, 99.0), "rare": (0.0, 0.9), "medium": (0.9, 2.5), "often": (2.0, 99.0)}    # bars of a pattern: mystyle "busy"
PARS = {"rare": ("breathe",), "medium": ("pulse13", "pulse"), "often": ("chase", "pingpong", "alternate")}      # for the other bases
NAME_MAX = 24
PLAIN = {"base": "mój", "level": 1.0, "blink": "any", "colors": None, "motion": None, "cycle": None, "position": None,
         "strobe": True, "hit": True, "sources": None}
BUILT_IN = {
    "spokojny": PLAIN | {"level": 0.7, "blink": "rare", "motion": "circle", "cycle": 4, "strobe": False, "hit": False},
    "ostry meksyk": PLAIN | {"blink": "often", "motion": "circle", "cycle": 1},
}
SIZE = {4: "small", 2: "medium", 1: "large", 0.5: "large", 0.25: "large"}           # slow heads swing little, fast ones wide


def _file():
    return fragments.FOLDER.parent / "presety.json"


def _raw() -> dict:
    """The file as it is; ValueError when it cannot be read (then nothing is written over it)."""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f"pliku presetów nie da się przeczytać ({error})")
    if not isinstance(data, dict):
        raise ValueError("plik presetów jest uszkodzony")
    return data


def _saved() -> dict[str, dict]:
    """The good presets of the file; a broken one never takes the others with it."""
    out = {}
    try:
        for name, spec in _raw().items():
            try:
                out[name] = check(spec)
            except ValueError:
                pass
    except ValueError:
        pass
    return out


def everything() -> dict[str, dict]:
    return BUILT_IN | _saved()


def names() -> list[str]:
    """The presets that can play now: those made of the owner's patterns need them learned."""
    from .mystyle import newest
    learned = newest() is not None
    return [name for name, spec in everything().items() if learned or spec["base"] != "mój"]


def get(name: str, specs: dict | None = None) -> dict | None:
    """The preset: as the show remembers it (`specs`), else as it is now."""
    return (specs or {}).get(name) or everything().get(name)


def check(spec: dict) -> dict:
    """The preset with every value checked; ValueError says what is wrong."""
    if not isinstance(spec, dict):
        raise ValueError("zły opis presetu")
    s = PLAIN | {k: v for k, v in spec.items() if k in PLAIN}
    if s["base"] not in BASES:
        raise ValueError(f"nieznany styl bazowy „{s['base']}”")
    if isinstance(s["level"], bool) or not isinstance(s["level"], (int, float)) or not 0.2 <= s["level"] <= 1:
        raise ValueError("jasność presetu: od 20 do 100%")
    if s["blink"] not in BLINK:
        raise ValueError("miganie: jak w stylu, rzadko, średnio albo często")
    for key, allowed, what in (("motion", MOTIONS, "ruch"), ("cycle", CYCLES, "tempo głów"), ("position", POSITIONS, "pozycja głów")):
        if s[key] is not None and s[key] not in allowed:
            raise ValueError(f"{what}: nie ma „{s[key]}”")
    colors = s["colors"] or None
    if colors is not None and (not isinstance(colors, list) or len(colors) > 4 or not all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors)):
        raise ValueError("kolory: od jednego do czterech")
    sources = s["sources"] or None
    if sources is not None and (not isinstance(sources, list) or not all(isinstance(x, str) for x in sources)):
        raise ValueError("zła lista utworów")
    if not all(isinstance(s[k], bool) for k in ("strobe", "hit")):
        raise ValueError("stroboskop i błysk: tak albo nie")
    return s | {"level": round(float(s["level"]), 2), "colors": colors, "sources": sources}


def save(name: str, spec: dict, was: str | None = None) -> str:
    """Write a preset under a name; `was`: its name before (renamed). Returns the tidied name."""
    from .generate import STYLES
    from .mystyle import NAME
    name, spec, saved = " ".join(str(name).split()), check(spec), _raw()
    if not 1 <= len(name) <= NAME_MAX or not name.isprintable():
        raise ValueError(f"nazwa presetu: od 1 do {NAME_MAX} znaków")
    if name.casefold() in (s.casefold() for s in [*STYLES, NAME]):
        raise ValueError(f"„{name}” to nazwa stylu z programu: wybierz inną")
    taken = next((n for n in {**BUILT_IN, **saved} if n.casefold() == name.casefold() and n != was), None)
    if taken:
        raise ValueError(f"preset „{taken}” już jest: wybierz inną nazwę")
    out = {name if n == was else n: spec if n == was else s for n, s in saved.items()}         # renamed in its place
    _write(out | {name: spec})
    return name


def delete(name: str) -> None:
    """Remove an own preset, or bring a changed built-in one back to how it was."""
    saved = _raw()
    if name not in saved:
        raise ValueError(f"„{name}” to gotowy preset: nie ma czego usuwać" if name in BUILT_IN else f"nie ma presetu „{name}”")
    _write({n: s for n, s in saved.items() if n != name})


def _write(presets: dict) -> None:
    file = _file()
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(file.name + ".tmp")
    temp.write_text(json.dumps(presets, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, file)


def listing() -> dict:
    """Everything the page's preset editor needs."""
    from .mystyle import newest
    saved, style = _saved(), fragments.load(newest() or "")
    songs = {p["from"]: p["title"] for p in style["phrases"]} if style else {}
    return {"presets": [{"name": n, "spec": s, "built_in": n in BUILT_IN, "changed": n in BUILT_IN and n in saved} for n, s in everything().items()],
            "plain": PLAIN, "bases": [b for b in BASES if b != "mój" or style], "blink": list(BLINK), "motions": list(MOTIONS), "cycles": [4, 2, 1],
            "positions": list(POSITIONS), "songs": sorted(([k, v] for k, v in songs.items()), key=lambda s: s[1].casefold())}
