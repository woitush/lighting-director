"""Checks the settings file and says what the program understood, without lighting anything.

    python -m lightshow.sprawdz [another-file.json]
"""

from __future__ import annotations

from pathlib import Path
import sys

NAMES = {"par": "PAR", "par_uv": "PAR z UV", "head": "głowa", "cob": "COB", "laser": "laser", "fog": "dym"}
OUTPUTS = {"stage": "lampy sceny (interfejs USB)", "artnet": "lampy sceny (Art-Net)", "hue": "Philips Hue", "govee": "Govee", "home_assistant": "Home Assistant"}
ALLOW = {"strobe": "stroboskop", "lasers": "lasery", "fog": "dym"}


def report(room: dict) -> list[str]:
    size = room["room"]
    out = [f"Pokój: {size['width_m']:g} x {size['depth_m']:g} m, wysokość {size['ceiling_m']:g} m", "", f"Lampy: {len(room['lamps'])}"]
    for lamp in sorted(room["lamps"], key=lambda lamp: lamp["start"]):
        x, y, z = lamp["pos"]
        out.append(f"  DMX {lamp['start']:3}–{lamp['start'] + lamp['width'] - 1:<3}  {NAMES[lamp['kind']]:<9} {lamp['name']}  (x {x:g}, y {y:g}, z {z:g})")
    out += ["", f"Światła domowe: {len(room['home']['lights'])}", f"Bazy VirtualDJ: {len(room['virtualdj']['databases'])}"]
    out += [f"Foldery z muzyką: {len(room['music']['folders'])}"] if room["music"]["folders"] else []
    out += [f"  UWAGA: nie ma folderu {path}" for path in room["music"]["folders"] if not Path(path).is_dir()]
    out += [f"  UWAGA: nie ma pliku {path}" for path in room["virtualdj"]["databases"] if not Path(path).is_file()]
    say = lambda names, switches: ", ".join(name for key, name in names.items() if switches[key]) or "nic"
    out += ["", f"Prawdziwe lampy, które program może zapalić po starcie z --lampy: {say(OUTPUTS, room['output'])}", f"Dozwolone: {say(ALLOW, room['allow'])}"]
    if room["allow"]["lasers"]:
        ready = {look["laser"] for look in room["laser_looks"]}
        out += [f"  {lamp['name']}: bez wpisu w laser_looks świeci tylko w symulatorze" for lamp in room["lamps"] if lamp["kind"] == "laser" and lamp["key"] not in ready]
    return out


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        from . import settings
        path = Path(argv[0]) if argv else settings.FILE if settings.FILE.is_file() else settings.EXAMPLE
        room = settings.read(path)
    except SystemExit as error:
        print(error)
        return 1
    print(f"Plik: {path}\n")
    print("\n".join(report(room)))
    print("\nPlik jest poprawny.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
