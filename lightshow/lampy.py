"""Finds a lamp in the library and writes the line for the settings file. Lights nothing, changes nothing.

    python -m lightshow.lampy intimidator spot                  lamps with these words, and their modes
    python -m lightshow.lampy chauvet-dj/intimidator-spot-110 12ch   the line to paste, with a free DMX address

The free address in steps of ten and the DIP switches follow `lighting/patch.py` of dj-lights,
https://github.com/gatordevin/dj-lights, Copyright (c) 2026 Devin Willis, MIT License (LICENSES/MIT-dj-lights.txt).
"""

from __future__ import annotations

import json
import sys

from . import ofl, settings

KIND = {"par": "reflektor RGB", "par_uv": "reflektor RGB z UV", "head": "ruchoma głowa", "cob": "białe światło ze ściemniaczem", "fog": "wytwornica dymu"}


def free_address(lamps: list[dict], width: int) -> int:
    taken = {a for lamp in lamps for a in range(lamp["start"], lamp["start"] + lamp["width"])}
    for step in (10, 1):                                  # round numbers first: easier to set on the lamp
        for start in range(1, 514 - width, step):
            if not taken.intersection(range(start, start + width)):
                return start
    raise ofl.NotThis(f"w tym uniwersum DMX nie ma już miejsca na {width} kanałów")


def switches(address: int) -> list[int]:
    """Which of the nine DIP switches are up for this address."""
    return [n + 1 for n in range(9) if address >> n & 1]


def about(fixture: str) -> list[str]:
    out = []
    for mode in ofl.modes(ofl.load(fixture)):
        try:
            made = ofl.profile(fixture, mode)
            out.append(f"    {mode}: {KIND[made['kind']]}, kanałów: {made['width']}")
        except ofl.NotThis as error:
            out.append(f"    {mode}: nie, {error}")
    return out


def line(fixture: str, mode: str | None, lamps: list[dict]) -> list[str]:
    made = ofl.profile(fixture, mode)
    keys, n = {lamp["key"] for lamp in lamps}, 1
    base = {"par_uv": "par"}.get(made["kind"], made["kind"])
    while f"{base}_{n}" in keys:
        n += 1
    start = free_address(lamps, made["width"])
    entry = {"key": f"{base}_{n}", "name": f"{ofl.load(fixture)['name']} {n}", "fixture": fixture} | ({"mode": mode} if mode else {}) | {"address": start, "x": 1.0, "y": 1.0, "z": 2.4}
    return [f"{ofl.load(fixture)['name']}, {KIND[made['kind']]}, kanałów: {made['width']}", "",
            "Wklej do części „lamps” i popraw nazwę oraz miejsce (x, y, z w metrach):", "", f"  {json.dumps(entry, ensure_ascii=False)}", "",
            f"Na lampie ustaw tryb {mode or ofl.modes(ofl.load(fixture))[0]} i adres DMX {start} (przełączniki DIP w górę: {', '.join(map(str, switches(start)))}).",
            "Opis pochodzi od innych użytkowników. Porównaj go z instrukcją i zacznij od małej jasności, stojąc przy wyłączniku."]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if not argv:
        print(__doc__.split("The free address")[0].strip())
        return 1
    try:
        if "/" in argv[0]:
            mode = " ".join(argv[1:]) or None
            if mode is None and len(ofl.modes(ofl.load(argv[0]))) > 1:
                print("\n".join([f"{argv[0]}: wybierz tryb", *about(argv[0])]))
                return 0
            print("\n".join(line(argv[0], mode, settings.read()["lamps"])))
            return 0
        found = ofl.search(" ".join(argv))
        for name in found:
            print("\n".join([name, *about(name)]))
        if not found:
            print("Nie ma takiej lampy w bibliotece. Spróbuj samego modelu albo jednego słowa, albo opisz ją sam w „profiles”.")
        return 0 if found else 1
    except (ofl.NotThis, settings.SettingsError) as error:
        print(error)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
