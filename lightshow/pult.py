"""The desk of the Występ page ("Pult"): what the show may light at all, and the dark that waits for the drop.

From the bottom up: the show (or the loops), the looks and the mixer; the operator's colours, aim and brightness; the
muted groups; the dark (a blackout, or "Cisza do dropu": everything but the Hue spots); and on top what the owner holds
or has switched on himself: flash, strobe, lasers, UV, smoke. Those shine over a muted group and over the dark too.

One list of buttons (buttons()), pressed from three places: the page, the DDJ-800's pads (VirtualDJ sends each as a note,
vdj/Lightshow_pads.xml) and the Stream Deck (GET and POST /pult).
"""

from __future__ import annotations

from .palettes import PALETTES
from .settings import NAMES

GROUPS = {"pars": "PAR-y", "heads": "Głowy", "cob": "COB", "uv": "UV", "lasers": "Lasery", "home": "Dom"}
KINDS = {"pars": ("par", "par_uv"), "heads": ("head",), "cob": ("cob",), "lasers": ("laser",)}
KEPT = ("spot",)             # the home lamps that shine on in "Cisza do dropu": Hue


def mute(frame: dict, rig, groups) -> None:
    """The groups go dark, in place. "home" is no stage lamp (Live._home_hand)."""
    dark = {kind for group in groups for kind in KINDS.get(group, ())}
    for key, state in frame.items():
        if rig.fixtures[key].kind in dark:
            state.intensity = 0.0
        if "uv" in groups:
            state.uv = 0.0


class Quiet:
    """Dark until the next drop. `skip`: the drop it was pressed in (track, first bar); that one does not end it."""

    def __init__(self, track: str | None, section: dict | None):
        self.skip = (track, section["start_bar"]) if section and section["kind"] == "drop" else None

    def lasts(self, track: str | None, show, bar: float) -> bool:
        """Is it still dark at this place? A track whose drops nobody knows ends it: never dark for good."""
        if not knows_drops(show):
            return False
        section = section_at(show, bar)
        return section is None or section["kind"] != "drop" or (track, section["start_bar"]) == self.skip

    def step(self, track: str | None, show, bar: float) -> bool:
        """The same for the light going out now; it also notices that the drop it was pressed in is over."""
        if not self.lasts(track, show, bar):
            return False
        section = section_at(show, bar)
        if self.skip is not None and (section is None or (track, section["start_bar"]) != self.skip):
            self.skip = None
        return True


def section_at(show, bar: float) -> dict | None:
    return next((s for s in show.track.get("sections") or [] if s["start_bar"] <= bar < s["end_bar"]), None)


def knows_drops(show) -> bool:
    return show is not None and any(s["kind"] == "drop" for s in show.track.get("sections") or [])


# ---- the buttons
LIVE = {"blackout": "Blackout", "strobe": "Strobo", "flash": "Błysk", "fog": "Dym", "uv": "UV"}
ONCE = {"quiet": "Cisza do dropu", "loop": "Inny loop", "loop_off": "Zakończ loop", "let_go": "Puść wszystko"}
AIMS = {"console": "Konsola", "centre": "Środek", "left": "Lewo", "right": "Prawo", "up": "W górę"}
# For a small key: up to two lines of eight letters, and a colour.
SHORT = {"quiet": "Cisza do\ndropu", "loop": "Inny\nloop",
         "loop_off": "Zakończ\nloop", "let_go": "Puść\nwszystko"}
COLORS = {"blackout": "#ff4d5e", "strobe": "#ffffff", "flash": "#ffffff", "fog": "#b1b3b9", "uv": "#8b5cf6", "laser": "#39e75f",
          "quiet": "#b79bff", "loop": "#56c7bb", "loop_off": "#56c7bb", "let_go": "#f6f1e6",
          "mute": "#f2b544", "heads": "#b79bff"}
DOES = ("toggle", "on", "off", "down", "keep", "up")
WAYS = ("hold", "click")

PAD_NOTE = 0x40              # pad 1; 9-16 are the pads with SHIFT
PADS = [{"button": button, "way": way} for button, way in (
    ("blackout", "hold"), ("quiet", "click"), ("strobe", "hold"), ("fog", "hold"),
    ("laser 1", "hold"), ("laser 2", "hold"), ("loop", "click"), ("let_go", "click"),
    ("mute:pars", "click"), ("mute:heads", "click"), ("mute:cob", "click"), ("mute:lasers", "click"),
    ("mute:home", "click"), ("uv", "click"), ("flash", "hold"), ("let_go", "click"))]


def buttons(lasers=()) -> dict[str, dict]:
    """id -> {"label", "group", "holds"}: everything that can be pressed; holds: it can also work while it is held."""
    out = {key: {"label": label, "group": "live", "holds": True} for key, label in LIVE.items()}
    out |= {key: {"label": NAMES.get(key, key), "group": "live", "holds": True} for key in lasers}
    out |= {key: {"label": label, "group": "live", "holds": False} for key, label in ONCE.items()}
    out |= {f"mute:{key}": {"label": f"Wycisz: {label}", "group": "mute", "holds": False} for key, label in GROUPS.items()}
    out |= {f"palette:{name}": {"label": name, "group": "palette", "holds": False, "colors": list(dict.fromkeys(p["par_colors"]))[:3]}
            for name, p in PALETTES.items()}
    out |= {f"heads:{key}": {"label": f"Głowy: {label}", "group": "heads", "holds": False} for key, label in AIMS.items()}
    for key, about in out.items():                    # the order of this list is the order on every page
        group, _, which = key.partition(":")
        name = GROUPS[which] if group == "mute" else AIMS[which] if group == "heads" else about["label"]
        about["short"] = SHORT.get(key) or _two_lines(name)
        about["color"] = about["colors"][0] if group == "palette" else COLORS.get("laser" if key in lasers else group, "#ecebe7")
    return out


def _two_lines(name: str, wide: int = 8) -> str:
    lines = [""]
    for word in name.split():
        if lines[-1] and len(lines[-1]) + 1 + len(word) > wide:
            lines.append("")
        lines[-1] = f"{lines[-1]} {word}".strip()[:wide]
    return "\n".join(lines[:2])


def first_pads(lasers=()) -> list[dict]:
    """What the pads do at first; "laser 1" and "laser 2" are the first two lasers of this rig, or nothing."""
    known = buttons(lasers)
    names = {f"laser {n}": key for n, key in enumerate(lasers, 1)}
    return [check_pad(name if (name := names.get(p["button"], p["button"])) in known else None, p["way"], known) for p in PADS]


def check_pad(button, way, known) -> dict:
    if button is not None and button not in known:
        raise ValueError(f"nie ma takiego przycisku: {button}")
    if way not in WAYS:
        raise ValueError("pad: „hold” (działa, póki trzymasz) albo „click” (klik włącza i wyłącza)")
    return {"button": button, "way": way if button is not None and known[button]["holds"] else "click"}
