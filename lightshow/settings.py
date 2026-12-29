"""The one file that says what is in the room: `ustawienia.json` in the data folder.

Room, lamps, their DMX addresses, the home lights, where VirtualDJ keeps its files and what is allowed to light all
come from here; nothing about a particular room is written in the code. The data folder is `dane` next to the program
(or LIGHTSHOW_DATA). Before there is one, the made-up room of `przyklad/ustawienia.json` is used: simulator only.

What a file leaves out is the safe thing: no real lamps, no strobe, no lasers, no smoke.
How to write it: docs/USTAWIENIA.md. Checking it without lighting anything: `python -m lightshow.sprawdz`.
"""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import shutil
import tempfile
import threading

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "przyklad" / "ustawienia.json"
DATA = Path(os.environ.get("LIGHTSHOW_DATA") or ROOT / "dane").resolve()
FILE = DATA / "ustawienia.json"
KEYS = DATA / "prywatne"             # keys to Hue and Home Assistant; never in the repository

PARTS = ("about", "output", "artnet", "allow", "room", "crowd_zone", "dj_console", "pipes", "furniture", "profiles", "lamps", "head", "fog", "laser_looks",
         "home", "virtualdj", "music", "soundswitch")
KINDS = ("par", "par_uv", "head", "cob", "laser", "fog")
NEEDED = {"par": ("red", "green", "blue"), "par_uv": ("red", "green", "blue", "uv"), "head": ("pan", "tilt", "dimmer"),
          "cob": ("intensity",), "laser": (), "fog": ("smoke",)}
ALLOW = ("strobe", "lasers", "fog")
OUTPUTS = ("stage", "artnet", "hue", "govee", "home_assistant")
HOME_KINDS = ("spot", "hexa", "glide", "strip", "back")
_MUSIC_SETTINGS_LOCK = threading.Lock()
FURNITURE = ("desk", "table", "sofa", "speaker", "cabinet", "door", "window", "plant")
WHEEL = {"white": 0, "red": 10, "orange": 20, "yellow": 30, "green": 40, "blue": 50, "magenta": 60, "cyan": 70}
HEAD = {"pan_range_deg": 540.0, "tilt_range_deg": 270.0, "pan_offset_deg": 0.0, "tilt_zero_down": True, "pan_reversed": False, "shutter_open": 255}
HANG = {"axis_down_deg": 90.0, "side_deg": 0.0, "pan_zero_deg": 0.0}          # from the ceiling, straight down at mid tilt


class SettingsError(SystemExit):
    """Something in the file cannot be used; the message says what and where, in words for its owner."""


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _byte(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 255


def _switches(data: dict, name: str, known: tuple, wrong: list[str]) -> dict[str, bool]:
    given = data.get(name) or {}
    if not isinstance(given, dict):
        wrong.append(f"„{name}” ma być listą włączników w nawiasach {{ }}")
        given = {}
    for key, value in given.items():
        if key not in known:
            wrong.append(f"„{name}”: nie ma włącznika „{key}”; są: {', '.join(known)}")
        elif not isinstance(value, bool):                 # "false" in quotes would read as yes: never guess here
            wrong.append(f"„{name}.{key}”: wpisz true albo false, bez cudzysłowu")
    return {key: given.get(key) is True for key in known}


def _room(data: dict, wrong: list[str]) -> dict:
    room = data.get("room")
    sizes = ("width_m", "depth_m", "ceiling_m")
    if not isinstance(room, dict) or not all(_number(room.get(k)) and 1 <= room[k] <= 100 for k in sizes):
        wrong.append("„room”: podaj width_m, depth_m i ceiling_m w metrach (od 1 do 100)")
        room = {"width_m": 6.0, "depth_m": 4.0, "ceiling_m": 2.7}
    width, depth = room["width_m"], room["depth_m"]
    zone = data.get("crowd_zone") or {"x1": 0.25 * width, "y1": 0.25 * depth, "x2": 0.75 * width, "y2": 0.75 * depth}
    if not all(_number(zone.get(k)) for k in ("x1", "y1", "x2", "y2")) or not (0 <= zone["x1"] < zone["x2"] <= width and 0 <= zone["y1"] < zone["y2"] <= depth):
        wrong.append("„crowd_zone”: x1 < x2 i y1 < y2, wewnątrz pokoju")
    desk = data.get("dj_console") or {"x": 0.1 * width, "y": 0.5 * depth}
    if not all(_number(desk.get(k)) for k in ("x", "y")):
        wrong.append("„dj_console”: podaj x i y")
    for piece in data.get("furniture") or []:
        if not isinstance(piece, dict) or piece.get("kind") not in FURNITURE or not _number(piece.get("x")) or not _number(piece.get("y")):
            wrong.append(f"„furniture”: każdy mebel ma kind ({', '.join(FURNITURE)}), x i y; popraw {piece}")
    return {"room": {k: float(room[k]) for k in sizes}, "crowd_zone": zone, "dj_console": desk, "furniture": data.get("furniture") or [],
            "pipes": data.get("pipes") or []}


def _extras(profile: dict) -> str | None:
    """What is wrong with the parts of a profile that few lamps need: rest, dimmer_range, head."""
    rest, stretch, head = profile.get("rest") or {}, profile.get("dimmer_range"), profile.get("head") or {}
    if not isinstance(rest, dict) or not all(name in profile["channels"] and _byte(value) for name, value in rest.items()):
        return "rest to nazwy kanałów z channels i ich stałe wartości od 0 do 255"
    if played := [n for n in rest if n in ("intensity", "dimmer", "red", "green", "blue", "uv", "white", "smoke", "pan", "tilt") or n.startswith("cell")]:
        return f"rest nie może trzymać kanałów, którymi gra program: {', '.join(played)}"
    if rest and profile["kind"] in ("laser", "fog"):
        return "laser i dym nie mogą mieć rest: ich kanały stoją na 0, dopóki im nie pozwolisz"
    if stretch is not None and not (isinstance(stretch, list) and len(stretch) == 2 and all(_byte(v) for v in stretch) and stretch[0] < stretch[1]):
        return "dimmer_range to dwie liczby, od której do której wartości kanał ściemnia, na przykład [8, 134]"
    if head and profile["kind"] != "head":
        return "część head ma sens tylko w profilu głowy"
    if unknown := [k for k in head if k not in (*HEAD, "wheel")]:
        return f"head: nieznane wpisy {', '.join(unknown)}"
    if any(not _number(head[k]) or not 90 <= head[k] <= 720 for k in ("pan_range_deg", "tilt_range_deg") if k in head):
        return "head: pan_range_deg i tilt_range_deg to stopnie od 90 do 720"
    if "shutter_open" in head and (not _byte(head["shutter_open"]) or head["shutter_open"] == 0):
        return "head.shutter_open: wartość kanału od 1 do 255"
    if any(k in head and not isinstance(head[k], bool) for k in ("tilt_zero_down", "pan_reversed")) or "pan_offset_deg" in head and not _number(head["pan_offset_deg"]):
        return "head: tilt_zero_down i pan_reversed to true albo false, pan_offset_deg to liczba stopni"
    wheel = head.get("wheel")
    if wheel is not None and not (isinstance(wheel, dict) and wheel and all(c in WHEEL and _byte(v) for c, v in wheel.items())):
        return f"head.wheel: kolory ({', '.join(WHEEL)}) z wartościami od 0 do 255"
    return None


def _lamps(data: dict, room: dict, wrong: list[str]) -> list[dict]:
    profiles, out, taken, keys = data.get("profiles") or {}, [], {}, set()
    for name, profile in profiles.items():
        kind, channels = profile.get("kind"), profile.get("channels")
        if kind not in KINDS:
            wrong.append(f"profil „{name}”: kind musi być jednym z: {', '.join(KINDS)}")
        elif not isinstance(channels, dict) or not all(isinstance(c, int) and not isinstance(c, bool) and 1 <= c <= 512 for c in channels.values()):
            wrong.append(f"profil „{name}”: channels to numery kanałów od 1, na przykład {{\"red\": 1}}")
        elif missing := [c for c in NEEDED[kind] if c not in channels]:
            wrong.append(f"profil „{name}” ({kind}): brakuje kanałów {', '.join(missing)}")
        elif len(set(channels.values())) != len(channels):
            wrong.append(f"profil „{name}”: dwie funkcje mają ten sam numer kanału")
        elif said := _extras(profile):
            wrong.append(f"profil „{name}”: {said}")
        elif kind == "laser" and not channels and "width" not in profile:
            wrong.append(f"profil „{name}”: laser musi mieć width, czyli liczbę swoich kanałów")
    if wrong:
        return []
    for lamp in data.get("lamps") or []:
        key = lamp.get("key")
        if not isinstance(key, str) or not key or not key.replace("_", "").isalnum() or not key.isascii():
            wrong.append(f"lampa {lamp}: key to krótka nazwa z liter, cyfr i znaku _"); continue
        if key in keys:
            wrong.append(f"lampa „{key}” jest wpisana dwa razy"); continue
        keys.add(key)
        if "fixture" in lamp:                              # from the library of lamps
            from .ofl import NotThis, profile as ready
            try:
                profile = ready(lamp["fixture"], lamp.get("mode"))
            except NotThis as error:
                wrong.append(f"lampa „{key}”: {error}"); continue
        else:
            profile = profiles.get(lamp.get("profile"))
        if profile is None:
            wrong.append(f"lampa „{key}”: nie ma profilu „{lamp.get('profile')}”"); continue
        width = max([*profile["channels"].values(), int(profile.get("width", 1))])
        start = lamp.get("address")
        if not isinstance(start, int) or isinstance(start, bool) or not 1 <= start <= 513 - width:
            wrong.append(f"lampa „{key}”: address od 1 do {513 - width} (lampa zajmuje {width} kanałów)"); continue
        place = [lamp.get("x"), lamp.get("y"), lamp.get("z", room["room"]["ceiling_m"] - 0.1)]
        edges = [room["room"][k] for k in ("width_m", "depth_m", "ceiling_m")]
        if not all(_number(v) and 0 <= v <= edge for v, edge in zip(place, edges)):
            wrong.append(f"lampa „{key}”: x, y i z w metrach, wewnątrz pokoju"); continue
        for address in range(start, start + width):
            if address in taken:
                wrong.append(f"lampy „{taken[address]}” i „{key}” mają wspólny kanał DMX {address}")
                break
            taken[address] = key
        hang = lamp.get("hang")
        if hang is not None and not (isinstance(hang, dict) and all(_number(hang.get(k, HANG[k])) for k in HANG)):
            wrong.append(f"lampa „{key}”: hang ma mieć liczby {', '.join(HANG)}"); continue
        out.append({"key": key, "name": lamp.get("name", key), "kind": profile["kind"], "start": start, "width": width, "channels": dict(profile["channels"]),
                    "pos": tuple(float(v) for v in place), "hang": HANG | (hang or {}), "beam": profile.get("beam"),
                    "rest": {profile["channels"][name]: value for name, value in (profile.get("rest") or {}).items()},
                    "dimmer": tuple(profile["dimmer_range"]) if profile.get("dimmer_range") else None,
                    "head": {k: float(v) if k.endswith("_deg") else v for k, v in (profile.get("head") or {}).items()} if profile["kind"] == "head" else {}})
    if sum(lamp["kind"] == "fog" for lamp in out) > 1:
        wrong.append("program zna jedną wytwornicę dymu")
    if out and not any(lamp["kind"] in ("par", "par_uv", "head") for lamp in out):
        wrong.append("potrzebny jest co najmniej jeden PAR albo jedna głowa")
    if not data.get("lamps"):
        wrong.append("„lamps”: wpisz co najmniej jedną lampę")
    return out


def _lasers(data: dict, lamps: list[dict], wrong: list[str]) -> list[dict]:
    """The looks a laser may show, each with every channel's value written out by the person who saw it."""
    widths, out = {lamp["key"]: lamp["width"] for lamp in lamps if lamp["kind"] == "laser"}, []
    for look in data.get("laser_looks") or []:
        channels = look.get("channels")
        if look.get("laser") not in widths:
            wrong.append(f"„laser_looks”: nie ma lasera „{look.get('laser')}”")
        elif not isinstance(channels, dict) or not all(str(c).isdigit() and 1 <= int(c) <= widths[look["laser"]] and isinstance(v, int) and 0 <= v <= 255 for c, v in channels.items()):
            wrong.append(f"„laser_looks” dla „{look['laser']}”: channels to numer kanału i wartość 0–255")
        else:
            out.append(look)
    return out


def _artnet(data: dict, output: dict, wrong: list[str]) -> dict:
    """Where the Art-Net node is; only looked at when it is switched on."""
    part = data.get("artnet") or {}
    out = {"host": part.get("host") or "", "universe": part.get("universe", 0)}
    if output["artnet"]:
        from .artnet import address
        if not out["host"]:
            wrong.append("„artnet.host”: wpisz adres urządzenia Art-Net, na przykład 192.168.1.50")
        else:
            try:
                address(out["host"])
            except ValueError as error:
                wrong.append(f"„artnet.host”: {error}")
        if not isinstance(out["universe"], int) or isinstance(out["universe"], bool) or not 0 <= out["universe"] < 32768:
            wrong.append("„artnet.universe”: liczba od 0 do 32767")
        if output["stage"]:
            wrong.append("„output”: lampy sceny mają jedno wyjście, włącz „stage” albo „artnet”")
    return out


def _home(data: dict, wrong: list[str]) -> dict:
    home = data.get("home") or {}
    lights = home.get("lights") or []
    seen = set()
    for light in lights:
        if light.get("kind") not in HOME_KINDS or not isinstance(light.get("key"), str) or light["key"] in seen \
                or not isinstance(light.get("pos"), list) or len(light["pos"]) != 3 or not all(_number(v) for v in light["pos"]):
            wrong.append(f"„home.lights”: każde światło ma własny key, kind ({', '.join(HOME_KINDS)}) i pos [x, y, z]; popraw {light.get('key')}")
        elif light["kind"] == "strip" and not light.get("path"):
            wrong.append(f"listwa „{light['key']}”: podaj path, czyli punkty [x, y], przez które biegnie")
        seen.add(light.get("key"))
    return {"lights": lights, "hue_zone": home.get("hue_zone") or "Lighting Director", "scripts": home.get("scripts") or "pokaz_swiatel",
            "my_address": home.get("my_address") or None}


def check(data: dict) -> dict:
    """The file's content, completed with safe defaults; SettingsError lists everything that is wrong."""
    if not isinstance(data, dict):
        raise SettingsError("ustawienia mają być jednym obiektem w nawiasach { }")
    data, wrong = copy.deepcopy(data), []
    if unknown := [k for k in data if k not in PARTS]:
        wrong.append(f"nieznane części: {', '.join(unknown)}; są: {', '.join(PARTS)}")
    try:
        room = _room(data, wrong)
        lamps = _lamps(data, room, wrong)
        head = HEAD | {k: v for k, v in (data.get("head") or {}).items() if k != "wheel"}
        head["wheel"] = (data.get("head") or {}).get("wheel") or dict(WHEEL)
        if not isinstance(head["wheel"], dict) or not head["wheel"] or not all(_byte(v) for v in head["wheel"].values()):
            wrong.append("„head.wheel”: kolory z wartościami kanału od 0 do 255")
        elif unknown := [c for c in head["wheel"] if c not in WHEEL]:
            wrong.append(f"„head.wheel”: nieznane kolory {', '.join(unknown)}; są: {', '.join(WHEEL)}")
        if not _byte(head["shutter_open"]) or head["shutter_open"] == 0:
            wrong.append("„head.shutter_open”: wartość kanału od 1 do 255")
        for name in ("tilt_zero_down", "pan_reversed"):
            if not isinstance(head[name], bool):
                wrong.append(f"„head.{name}”: wpisz true albo false, bez cudzysłowu")
        if not _number(head["pan_offset_deg"]):
            wrong.append("„head.pan_offset_deg”: liczba stopni")
        smoke = (data.get("fog") or {}).get("on", 255)
        if not _byte(smoke):
            wrong.append("„fog.on”: wartość kanału dymu od 0 do 255")
        for name in ("pan_range_deg", "tilt_range_deg"):
            if not _number(head[name]) or not 90 <= head[name] <= 720:
                wrong.append(f"„head.{name}”: stopnie od 90 do 720")
        vdj = data.get("virtualdj") or {}
        out = {**room, "lamps": lamps, "head": head, "fog_on": smoke, "laser_looks": _lasers(data, lamps, wrong),
               "home": _home(data, wrong), "allow": _switches(data, "allow", ALLOW, wrong), "output": _switches(data, "output", OUTPUTS, wrong),
               "artnet": {}, "virtualdj": {"databases": [str(p) for p in vdj.get("databases") or []], "folder": vdj.get("folder") or "",
                             "midi_port": vdj.get("midi_port") or ""},
               "soundswitch": data.get("soundswitch") or {}}
        out["artnet"] = _artnet(data, out["output"], wrong)
        folders = (data.get("music") or {}).get("folders") or []
        if not isinstance(folders, list) or not all(isinstance(f, str) and f for f in folders):
            wrong.append("„music.folders”: lista folderów z muzyką, na przykład [\"D:\\\\Muzyka\"]")
        out["music"] = {"folders": folders}
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise SettingsError(f"czegoś brakuje albo coś jest nie na swoim miejscu ({error!r})") from None
    if wrong:
        raise SettingsError("\n".join(f"- {line}" for line in wrong))
    return out


def _once(pairs: list) -> dict:
    """An object whose names stand only once: of two `allow` blocks the last would win without a word."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise SettingsError(f"- „{key}” jest wpisane dwa razy w tym samym miejscu: zostaw jedno")
        out[key] = value
    return out


def read(path: Path | None = None) -> dict:
    path = Path(path) if path else FILE if FILE.is_file() else EXAMPLE
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_once)
    except SettingsError as error:
        raise SettingsError(f"Popraw plik ustawień {path}:\n{error}") from None
    except OSError as error:
        raise SettingsError(f"Nie da się otworzyć pliku ustawień {path} ({error.strerror}).") from None
    except ValueError as error:
        where = f"linia {error.lineno}, znak {error.colno}" if isinstance(error, json.JSONDecodeError) else "złe znaki"
        raise SettingsError(f"Plik ustawień {path} ma błąd w zapisie: {where}.\nCzęsto to brak przecinka albo cudzysłowu.") from None
    try:
        return check(data)
    except SettingsError as error:
        raise SettingsError(f"Popraw plik ustawień {path}:\n{error}") from None


def begin(say=print) -> None:
    """The first start: the example becomes the reader's own file, to be changed at will."""
    if FILE.is_file():
        return
    DATA.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(EXAMPLE, FILE)
    say(f"Pierwsze uruchomienie: przykładowy pokój zapisałem w {FILE}. Tam opiszesz swój.")


def add_music_folder(folder: Path) -> bool:
    """Keep the original settings on disk and add one path to music.folders."""
    with _MUSIC_SETTINGS_LOCK:
        source = FILE if FILE.is_file() else EXAMPLE
        original = source.read_bytes()
        data = json.loads(original.decode("utf-8-sig"), object_pairs_hook=_once)
        check(data)
        music = data.get("music") or {}
        saved = list(music.get("folders") or [])
        target = os.path.normcase(os.path.normpath(str(folder)))
        if any(os.path.normcase(os.path.normpath(path)) == target for path in saved):
            return False
        data["music"] = music | {"folders": [*saved, str(folder)]}
        FILE.parent.mkdir(parents=True, exist_ok=True)
        part = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=FILE.parent, delete=False) as out:
                part = Path(out.name)
                json.dump(data, out, ensure_ascii=False, indent=2)
                out.write("\n")
            current = FILE.read_bytes() if FILE.is_file() else None
            if current != (original if source == FILE else None):
                raise OSError("Ustawienia zmieniły się podczas zapisu. Spróbuj jeszcze raz.")
            os.replace(part, FILE)
        finally:
            if part is not None:
                part.unlink(missing_ok=True)
        return True


ROOM = read()                        # what the rest of the program was started with
OUTPUT, ALLOWED, HOME, VIRTUALDJ = ROOM["output"], ROOM["allow"], ROOM["home"], ROOM["virtualdj"]


def keys(*kinds: str) -> tuple[str, ...]:
    """The lamps of these kinds, in the file's order."""
    return tuple(lamp["key"] for lamp in ROOM["lamps"] if lamp["kind"] in kinds)


PARS, HEADS, COBS, LASERS, FOGS = keys("par", "par_uv"), keys("head"), keys("cob"), keys("laser"), keys("fog")
NAMES = {lamp["key"]: lamp["name"] for lamp in ROOM["lamps"]}
