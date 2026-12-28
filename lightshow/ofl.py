"""Ready descriptions of lamps from the Open Fixture Library, turned into what our settings say about a lamp.

The library itself (`biblioteka/ofl.zip`, unchanged) is https://github.com/OpenLightingProject/open-fixture-library,
Copyright (c) 2017 Florian & Felix Edelmann, MIT License (LICENSES/MIT-open-fixture-library.txt).
Reading its channels, templates and switching channels follows `lighting/ofl.py` of dj-lights,
https://github.com/gatordevin/dj-lights, Copyright (c) 2026 Devin Willis, MIT License (LICENSES/MIT-dj-lights.txt);
changed: our own names, resting values, dimmers that share a channel with a strobe, and a refusal instead of a guess.

The descriptions are written by the lamps' users. A channel table can be wrong: the first try is at low light, by the switch.
"""

from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re
import zipfile

LIBRARY = Path(__file__).resolve().parent.parent / "biblioteka" / "ofl.zip"
RGB = {"white": (1, 1, 1), "red": (1, 0, 0), "orange": (1, 0.5, 0), "yellow": (1, 1, 0), "green": (0, 1, 0), "blue": (0, 0, 1),
       "magenta": (1, 0, 1), "cyan": (0, 1, 1)}
COLOURS = {"Red": "red", "Green": "green", "Blue": "blue", "UV": "uv"}
# What a channel nobody uses may stand at: these do not light, blink or run anything by themselves.
QUIET = {"NoFunction", "Generic", "PanTiltSpeed", "EffectSpeed", "EffectParameter", "EffectDuration", "SoundSensitivity", "Speed", "Time", "Focus",
         "Zoom", "Iris", "Frost", "ColorTemperature", "ColorIntensity", "Intensity", "StrobeSpeed", "StrobeDuration", "BladeInsertion", "BladeRotation",
         "BladeSystemRotation", "BeamPosition", "BeamAngle", "Rotation", "PrismRotation", "WheelRotation", "WheelSlotRotation"}


NOTHING = re.compile(r"(no|none|off|open|manual|disabled?|black(out)?|(no|without) (effect|function|colou?r|macro|program)s?|(colou?r|effect|macro|program)s? off)$")


class NotThis(ValueError):
    """This lamp or mode cannot be used; says why, in words for the owner."""


# ---- the library
@lru_cache(maxsize=1)
def _zip() -> zipfile.ZipFile:
    if not LIBRARY.is_file():
        raise NotThis(f"brakuje biblioteki lamp ({LIBRARY.name})")
    return zipfile.ZipFile(LIBRARY)


@lru_cache(maxsize=1)
def names() -> tuple[str, ...]:
    """Every lamp as "maker/model"."""
    return tuple(sorted(n[9:-5] for n in _zip().namelist() if n.startswith("fixtures/") and n.count("/") == 2 and n.endswith(".json")))


@lru_cache(maxsize=64)
def load(fixture: str) -> dict:
    key = str(fixture).strip().strip("/").lower()
    real = {name.lower(): name for name in names()}.get(key)
    if real is None:
        near = search(key.replace("/", " ").replace("-", " "), 3)
        raise NotThis(f"w bibliotece nie ma lampy „{fixture}”" + (f"; podobne: {', '.join(near)}" if near else ""))
    data = json.loads(_zip().read(f"fixtures/{real}.json"))
    return load(data["redirectTo"]) if "redirectTo" in data else data          # the same lamp under another brand


def search(words: str, limit: int = 20) -> list[str]:
    """Lamps whose maker or model has every one of these words; the shortest names first."""
    wanted = [w for w in re.split(r"[^a-z0-9]+", words.lower()) if w]
    hits = [n for n in names() if wanted and all(w in n.lower() for w in wanted)]
    return sorted(hits, key=lambda n: (len(n), n))[:limit]


# ---- reading one description
def _number(text, unit: str) -> float | None:
    found = re.fullmatch(rf"(-?[\d.]+){unit}", str(text or ""))
    return float(found[1]) if found else None


class _Doc:
    """The channels of one lamp: plain ones, fine ones, pixel templates and those that change meaning."""

    def __init__(self, data: dict):
        self.data, self.plain, self.templates = data, data.get("availableChannels", {}), data.get("templateChannels", {})
        self.fine = {alias: (name, k) for name, c in self.plain.items() for k, alias in enumerate(c.get("fineChannelAliases", []), 1)}
        matrix = data.get("matrix") or {}
        if "pixelKeys" in matrix:
            self.pixels = [k for z in matrix["pixelKeys"] for y in z for k in y if k]
        else:
            many = 1
            for n in matrix.get("pixelCount", [0]):
                many *= n
            self.pixels = [str(n) for n in range(1, many + 1)]
        self.groups, self.changing = list(matrix.get("pixelGroups", {})), {}
        for name, channel in [*self.plain.items(), *self.templates.items()]:
            for cap in caps(channel):
                for alias in cap.get("switchChannels", {}):
                    self.changing.setdefault(alias, name)

    def mode(self, mode: dict) -> list[tuple[str | None, str | None]]:
        """(channel, pixel) in DMX order."""
        out = []
        for entry in mode["channels"]:
            if entry is None or isinstance(entry, str):
                out.append((entry, self._pixel_of(entry)))
                continue
            over = entry.get("repeatFor")
            keys = over if isinstance(over, list) else self.groups if over == "eachPixelGroup" else self.pixels
            each = entry["templateChannels"]
            pairs = [(k, t) for k in keys for t in each] if entry.get("channelOrder", "perPixel") == "perPixel" else [(k, t) for t in each for k in keys]
            out += [(t.replace("$pixelKey", k) if t else None, k) for k, t in pairs]
        return out

    def _pixel_of(self, name: str | None) -> str | None:
        if name is None or name in self.plain or name in self.fine or name in self.changing:
            return None
        for template in self.templates:
            if found := re.fullmatch(re.escape(template).replace(re.escape("$pixelKey"), "(.+)"), name):
                return found[1]
        return None

    def channel(self, name: str, pixel: str | None) -> tuple[dict, int]:
        """(its description, 0 or which finer byte of it this is)"""
        if name in self.changing:                         # what it is while the channel that rules it rests
            ruler = self.plain.get(self.changing[name])
            if ruler is None or {c["type"] for c in caps(ruler)} & {"Intensity", "ColorIntensity", "Pan", "Tilt"}:
                raise NotThis(f"kanał „{name}” zmienia znaczenie zależnie od innych")
            now = at(caps(ruler), _rest(self.changing[name], ruler)).get("switchChannels", {}).get(name)
            if now is None or now in self.changing:
                raise NotThis(f"kanał „{name}” zmienia znaczenie zależnie od innych")
            return self.channel(now, pixel)
        if name in self.plain:
            return self.plain[name], 0
        if name in self.fine:
            return self.plain[self.fine[name][0]], self.fine[name][1]
        for template, channel in self.templates.items():
            if pixel is not None and template.replace("$pixelKey", pixel) == name:
                return channel, 0
            for k, alias in enumerate(channel.get("fineChannelAliases", []), 1):
                if pixel is not None and alias.replace("$pixelKey", pixel) == name:
                    return channel, k
        raise NotThis(f"opis nie mówi, co robi kanał „{name}”")


def caps(channel: dict) -> list[dict]:
    """What the channel does over its values, each with "at": (first, last) as one byte."""
    found = [channel["capability"]] if "capability" in channel else channel.get("capabilities", [])
    top = max((c.get("dmxRange", [0, 255])[1] for c in found), default=255)
    down = 0 if top <= 255 else 8 if top <= 65535 else 16
    return [c | {"at": tuple(v >> down for v in c.get("dmxRange", [0, 255 << down]))} for c in found]


def at(found: list[dict], value: int) -> dict:
    return next((c for c in found if c["at"][0] <= value <= c["at"][1]), {"type": "?", "at": (value, value)})


def blinks(cap: dict) -> bool:
    return cap["type"] == "ShutterStrobe" and cap.get("shutterEffect") not in ("Open", "Closed")


def _harmless(cap: dict) -> bool:
    if cap["type"] == "WheelSlot":
        return 1 in (cap.get("slotNumber"), cap.get("slotNumberStart"))
    if cap["type"] in ("ColorPreset", "Effect"):          # the first step of a list of programs is often "off"
        return bool(NOTHING.match(str(cap.get("comment") or cap.get("effectName") or "").strip().lower()))
    if cap["type"] == "Maintenance":
        return not re.search(r"reset|lamp|calib", str(cap.get("comment", "")).lower())
    if cap["type"] == "ShutterStrobe":
        return cap.get("shutterEffect") == "Open" or _number(cap.get("speedStart"), "Hz") == 0 or cap.get("speedStart") == "stop"
    return cap["type"] in QUIET


def _rest(name: str, channel: dict) -> int:
    """Where a channel we do not play stands, so that the lamp does nothing by itself."""
    found = caps(channel)
    if any(c["type"] == "ShutterStrobe" for c in found):
        for c in found:                                    # light without blinking
            if c["type"] == "ShutterStrobe" and c.get("shutterEffect") == "Open":
                return (c["at"][0] + c["at"][1]) // 2 if c["at"][0] else 0
    if any(c["type"] == "PanTiltSpeed" for c in found):   # as quick as it can
        c = next(c for c in found if c["type"] == "PanTiltSpeed")
        return c["at"][1] if str(c.get("speedEnd", "")).startswith("fast") else c["at"][0]
    default = channel.get("defaultValue")
    if isinstance(default, str) and (share := _number(default, "%")) is not None:
        default = round(share * 2.55)
    tries = [v for v in (default,) if isinstance(v, int) and 0 <= v <= 255] + [c["at"][0] for c in found if c["type"] == "NoFunction"] + [0]
    tries += [c["at"][0] for c in found if c["type"] == "WheelSlot" and _harmless(c)]
    for value in tries:
        if _harmless(at(found, value)):
            return value
    raise NotThis(f"kanał „{name}” zawsze coś włącza, nie ma w nim spokojnej wartości")


def _dimmer(name: str, channel: dict) -> list[int] | None:
    """None: 0-255 is dark to full. [lo, hi]: only this stretch dims; 0 is dark."""
    found = caps(channel)
    light = [c for c in found if c["type"] == "Intensity"]
    if len(light) != 1 or light[0].get("brightnessStart") in ("bright", "100%") or light[0].get("brightnessEnd") in ("off", "0%", "dark"):
        raise NotThis(f"ściemniacz „{name}” działa inaczej niż zwykle")
    lo, hi = light[0]["at"]
    if (lo, hi) == (0, 255):
        return None
    dark = at(found, 0)
    if hi - lo < 20 or lo and not (dark["type"] == "NoFunction" or dark["type"] == "ShutterStrobe" and dark.get("shutterEffect") == "Closed"):
        raise NotThis(f"ściemniacz „{name}” nie gaśnie przy 0")
    return [lo, hi]


def _turn(name: str, channel: dict, kind: str) -> float | None:
    found = caps(channel)
    if len(found) != 1 or found[0]["type"] != kind:
        raise NotThis(f"kanał „{name}” oprócz obrotu robi coś jeszcze")
    a, b = _number(found[0].get("angleStart"), "deg"), _number(found[0].get("angleEnd"), "deg")
    return abs(b - a) if a is not None and b is not None else None


def _slots(channel: dict):
    """The stretches of a wheel, one a slot, also when the description gives only the first and the last."""
    for cap in caps(channel):
        first, last = cap.get("slotNumberStart"), cap.get("slotNumberEnd")
        if not isinstance(first, int) or not isinstance(last, int) or first == last:
            yield cap
            continue
        a, b = cap["at"]
        for k in range(abs(last - first) + 1):
            place = round(a + (b - a) * k / abs(last - first))
            yield cap | {"slotNumber": first + (k if last > first else -k), "at": (place, place)}


def _wheel(data: dict, name: str, channel: dict) -> dict[str, int] | None:
    """Our colour names -> the middle of their stretch of the wheel; None: not a wheel of colours."""
    wheels, out, near = data.get("wheels", {}), {}, {}
    for cap in _slots(channel):
        slots = wheels.get(cap.get("wheel") or name, {}).get("slots", []) if cap["type"] == "WheelSlot" else []
        number = cap.get("slotNumber")
        if not any(s.get("type") == "Color" for s in slots) or not isinstance(number, int) or not 1 <= number <= len(slots):
            continue
        slot = slots[number - 1]
        colours = slot.get("colors") or []
        if slot.get("type") != "Open" and len(colours) != 1:
            continue                                          # two colours at once
        rgb = (1, 1, 1) if slot.get("type") == "Open" else tuple(int(colours[0].lstrip("#")[k:k + 2], 16) / 255 for k in (0, 2, 4))
        ours = min(RGB, key=lambda c: sum((a - b) ** 2 for a, b in zip(RGB[c], rgb)))
        far = sum((a - b) ** 2 for a, b in zip(RGB[ours], rgb))
        if far < 0.75 and far < near.get(ours, 9):
            near[ours], out[ours] = far, (cap["at"][0] + cap["at"][1]) // 2
    return out if len(out) > 1 else None


def modes(data: dict) -> list[str]:
    return [m.get("shortName") or m["name"] for m in data["modes"]]


def profile(fixture: str, mode: str | None = None) -> dict:
    """One lamp in one mode, as a profile of the settings file: kind, channels, width, rest, and dimmer or head when needed."""
    data = load(fixture)
    listed = data["modes"]
    if mode is None and len(listed) > 1:
        raise NotThis(f"lampa „{fixture}” ma kilka trybów, wpisz mode: {', '.join(modes(data))}")
    norm = lambda text: re.sub(r"[\s_-]+", "", str(text).lower())
    picked = listed[0] if mode is None else next((m for m in listed if norm(mode) in (norm(m.get("shortName", m["name"])), norm(m["name"]))), None)
    if picked is None:
        raise NotThis(f"lampa „{fixture}” nie ma trybu „{mode}”; są: {', '.join(modes(data))}")
    if {"Laser"} & set(data.get("categories", [])):
        raise NotThis("lasera nie bierzemy z biblioteki: opisz go sam i sprawdź każde ustawienie („laser_looks”)")
    return _convert(data, picked)


def _convert(data: dict, mode: dict) -> dict:
    doc, channels, rest, head, dimmer = _Doc(data), {}, {}, {}, None
    entries, turns, cells = doc.mode(mode), {}, []

    def spare(number: int, name: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "kanal"
        base = f"{base}_x" if base in ("intensity", "dimmer", "shutter", "red", "green", "blue", "uv", "pan", "tilt", "pan_fine", "tilt_fine",
                                       "color_wheel", "white", "smoke") or base.startswith("cell") else base
        return base if base not in channels else f"{base}_{number}"

    for number, (name, pixel) in enumerate(entries, 1):
        if name is None:
            channels[f"pusty_{number}"] = number
            continue
        channel, finer = doc.channel(name, pixel)
        found = caps(channel)
        kinds = {c["type"] for c in found} - {"NoFunction"}
        if finer:
            coarse = next(iter(kinds), "")
            ours = {"Pan": "pan_fine", "Tilt": "tilt_fine"}.get(coarse) if finer == 1 else None
            channels[ours if ours and ours not in channels else spare(number, name)] = number
            continue
        if "laser" in name.lower() or kinds & {"PanContinuous", "TiltContinuous"}:
            raise NotThis(f"kanał „{name}” to {'laser' if 'laser' in name.lower() else 'obrót bez końca'}")
        if kinds & {"Pan", "Tilt"}:
            kind = "Pan" if "Pan" in kinds else "Tilt"
            if kind.lower() in channels:
                raise NotThis("lampa ma kilka ruchomych głów na jednym adresie")
            channels[kind.lower()], turns[kind] = number, _turn(name, channel, kind)
            continue
        if kinds == {"ColorIntensity"} and (ours := COLOURS.get(found[-1].get("color"))):
            if len(found) != 1:
                raise NotThis(f"kanał „{name}” nie świeci równo od 0 do 255")
            if ours in channels:
                raise NotThis("w tym trybie każdy punkt ma własne kolory; wybierz tryb z jednym zestawem kolorów")
            channels[ours] = number
            continue
        if "Intensity" in kinds:
            stretch = _dimmer(name, channel)
            if pixel is not None or "intensity" in channels:
                cells.append((number, name, stretch))
            else:
                channels["intensity"], dimmer = number, stretch
            continue
        if kinds & {"Fog", "FogOutput"}:
            if len(found) != 1 or "smoke" in channels:
                raise NotThis(f"kanał dymu „{name}” działa inaczej niż zwykle")
            channels["smoke"] = number
            continue
        if "WheelSlot" in kinds and "color_wheel" not in channels and (wheel := _wheel(data, name, channel)):
            channels["color_wheel"], head["wheel"] = number, wheel
            continue
        ours = spare(number, name)
        channels[ours] = number
        if value := _rest(name, channel):
            rest[ours] = value

    colours = [c for c in ("red", "green", "blue") if c in channels]
    if "pan" in channels or "tilt" in channels:
        if not {"pan", "tilt", "intensity"} <= set(channels):
            raise NotThis("ruchoma głowa musi mieć obrót, pochylenie i ściemniacz")
        kind = "head"
        channels["dimmer"] = channels.pop("intensity")
        for ours, name in (("pan_range_deg", "Pan"), ("tilt_range_deg", "Tilt")):
            limit = turns[name] or (data.get("physical", {}).get("focus", {}).get(f"{name.lower()}Max"))
            if not isinstance(limit, (int, float)) or not 90 <= limit <= 720:
                raise NotThis("opis nie mówi, o ile stopni obraca się głowa")
            head[ours] = float(limit)
        if cells:
            raise NotThis("ta głowa ma kilka ściemniaczy")
        if len(colours) == 3 and "color_wheel" in channels:   # it mixes its colours: the wheel stays open
            channels["wheel_open"] = channels.pop("color_wheel")
            if open_ := head.pop("wheel").get("white"):
                rest["wheel_open"] = open_
    elif len(colours) == 3:
        kind = "par_uv" if "uv" in channels else "par"
        if cells:
            raise NotThis("w tym trybie lampa ma kilka ściemniaczy")
    elif "smoke" in channels:
        kind = "fog"
        if rest:
            raise NotThis("ta wytwornica potrzebuje stałych wartości na innych kanałach")
    elif "intensity" in channels and not colours:
        kind = "cob"
        for n, (number, name, stretch) in enumerate(cells, 2):
            if stretch != dimmer:
                raise NotThis(f"ściemniacz „{name}” działa inaczej niż pierwszy")
            channels[f"cell{n}"] = number
    else:
        raise NotThis("program nie ma takiego rodzaju lampy")
    if kind != "head":
        if head.pop("wheel", None):
            raise NotThis("reflektor z kołem kolorów: program umie takie tylko w ruchomych głowach")
    out = {"kind": kind, "channels": channels, "width": len(entries)}
    return out | ({"rest": rest} if rest else {}) | ({"dimmer_range": dimmer} if dimmer else {}) | ({"head": head} if head else {})
