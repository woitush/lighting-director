"""Bank 2 of the static looks: 32 looks for the lamps of the settings, in our parts.

    python -m lightshow.looks_bank2      # writes them to static-looks.json in the data folder (keeps banks 1, 3, 4)
"""

from __future__ import annotations

import json

from .effects import COBS, HEADS, PARS, deal
from .palettes import PALETTES, WARM, WHITE
from .settings import DATA, FOGS, LASERS, NAMES, keys

PLAIN = keys("par") or PARS                         # the PARs without UV, in two halves
LEFT_PARS, RIGHT_PARS = PLAIN[:(len(PLAIN) + 1) // 2], PLAIN[(len(PLAIN) + 1) // 2:]
BANK_PATH = DATA / "static-looks.json"


def _move(position, motion="stop", cycle=2, size="medium", phase="together"):
    return {"set": "move", "position": position, "motion": motion, "cycle": cycle, "step": False,
            "phase": phase, "size": size}


def _levels(keys, level):
    return {k: level for k in keys}


def bank2() -> list[dict]:
    looks = []
    for name, p in PALETTES.items():                                       # 1–8 colours, level goes through
        colors = dict(deal(PARS, p["par_colors"])) | dict(deal(HEADS, p["head_colors"]))
        looks.append({"name": name, "mode": "toggle", "group": "kolor", "parts": [{"set": "color", "colors": colors}]})
    moves = [("Slow Circle", _move("center", "circle", 4, "small")),          # 9–16 heads, position/motion only
             ("Wide Circle", _move("center", "circle", 2, "large")),
             ("Horizontal Scan", _move("center", "pan", 2, "medium")),
             ("Figure Eight", _move("center", "eight", 2, "medium")),
             ("Crossed Over", _move("crossed", "pan", 2, "small")),
             ("Up Beams", _move("up")),
             ("Aim Left", _move("left")),
             ("Aim Right", _move("right"))]
    looks += [{"name": n, "mode": "toggle", "group": "ruch", "parts": [part]} for n, part in moves]
    hits = [("COB A Hit", {k: float(k == COBS[0]) for k in COBS}),            # 17–20 hits, held like a pad
            ("COB B Hit", {k: float(k == COBS[-1]) for k in COBS}),
            ("PAR A Hit", _levels(LEFT_PARS, 1.0) | _levels(RIGHT_PARS, 0.0)),
            ("PAR B Hit", _levels(RIGHT_PARS, 1.0) | _levels(LEFT_PARS, 0.0))]
    looks += [{"name": n, "mode": "hold", "group": "hit", "parts": [{"set": "intensity", "levels": lv}]} for n, lv in hits]
    gobo = "kanał gobo niesprawdzony i niewidoczny w symulatorze"
    looks += [{"name": "Gobo Slow", "mode": "toggle", "group": "gobo", "parts": [], "disabled": gobo},
              {"name": "Gobo Fast", "mode": "toggle", "group": "gobo", "parts": [], "disabled": gobo}]
    strobe_keys = list(PARS) + list(COBS)
    looks += [{"name": "Strobe Sparse", "mode": "hold", "group": "strobo",
               "parts": [{"set": "strobe", "fixtures": strobe_keys, "hz": 6, "level": 0.8, "color": WHITE}]},
              {"name": "Strobe Peak", "mode": "hold", "group": "strobo",
               "parts": [{"set": "strobe", "fixtures": strobe_keys, "hz": 10, "level": 1.0, "color": WHITE}]}]
    spots = [("DJ Booth Spot", "dj", WARM, 0.65), ("Dance Centre Spot", "center", WHITE, 0.7),
             ("Stage Left Spot", "left", WHITE, 0.6), ("Stage Right Spot", "right", WHITE, 0.6)]
    looks += [{"name": n, "mode": "toggle", "group": "spot",
               "parts": [_move(pos), {"set": "color", "colors": {h: c for h in HEADS}},
                         {"set": "intensity", "levels": _levels(HEADS, lv)}]} for n, pos, c, lv in spots]
    second, first = [*reversed(LASERS[:2]), None, None][:2]
    looks += [{"name": NAMES[key], "mode": "hold", "group": "laser", "parts": [{"set": "laser", "laser": key, "level": 0.35, "color": color}]}
              if key else {"name": "Laser", "mode": "hold", "group": "laser", "parts": [], "disabled": "nie ma go w ustawieniach"}
              for key, color in ((second, "#ff1111"), (first, "#75ff00"))]
    puff = lambda level: [{"set": "fog", "level": level}] if FOGS else []
    looks += [{"name": "Fog Pulse", "mode": "hold", "group": "dym", "parts": puff(1.0)} | ({} if FOGS else {"disabled": "nie ma jej w ustawieniach"}),
              {"name": "Special FX Mute", "mode": "toggle", "group": "specjalne",
               "parts": [{"set": "intensity", "levels": {k: 0.0 for k in LASERS}}, *puff(0.0)]}]
    return looks


def main() -> None:
    data = {"banks": {"1": [None] * 32, "2": [None] * 32, "3": [None] * 32, "4": [None] * 32}}
    if BANK_PATH.is_file():
        data = json.loads(BANK_PATH.read_text(encoding="utf-8"))
    data["banks"]["2"] = bank2()
    BANK_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"zapisano {BANK_PATH}")


if __name__ == "__main__":
    main()
