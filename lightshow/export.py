"""Render every frame of a show to files the simulator (and lamp player) read."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .engine import render, to_dmx
from .rig import Rig
from .settings import DATA as OUT, NAMES
from .safety import guard
from .show import load_show, validate
from .warden import Warden


def unverified(cal: dict) -> list[str]:
    return [name for name in ("assign", "head", "cob") if not cal[name].get("verified")]


def export(show_path, out_dir, fps: int = 40) -> None:
    show = load_show(show_path)
    audio = Path(show.track["path"])
    if not audio.exists():
        raise FileNotFoundError(f"nie znaleziono pliku utworu: {audio} (czy dysk jest podłączony?)")
    rig = Rig.load()
    errors = validate(show, rig)
    if errors:
        raise ValueError("pokaz łamie zasady, nie eksportuję:\n" + "\n".join(errors))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    count = math.ceil(show.track["length_s"] * fps)
    heads: dict = {}
    warden = Warden()
    with open(out / "frames.bin", "wb") as frames:
        for index in range(count):
            state = render(show, rig, index / fps)
            warden.step(state, rig, index / fps, show.grid.seconds_per_bar)
            frames.write(guard(to_dmx(state, rig, rig.cal, heads), rig.cal, rig))

    (out / "rig.json").write_text(json.dumps(rig_json(rig), indent=1, ensure_ascii=False), encoding="utf-8")
    meta = {"fps": fps, "frames": count, **show_meta(show, rig)}
    (out / "meta.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")


def rig_json(rig: Rig, cal: dict | None = None) -> dict:
    fixtures = [{"key": f.key, "kind": f.kind, "pos": list(f.pos), "verified": f.verified, "start": f.start, "width": f.width, "beam": f.beam, "name": NAMES.get(f.key, f.key),
                 "channels": {attr: f.start + ch - 1 for attr, ch in f.channels.items()}, "dimmer": f.dimmer}
                for f in rig.fixtures.values()]
    return {"fixtures": fixtures, "calibration": cal or rig.cal, "room": rig.layout, "allow": rig.allow}


def show_meta(show, rig: Rig) -> dict:
    audio = Path(show.track["path"])
    sections = [{"bar": item.start_bar, "label": item.params.get("label", item.effect)}
                for item in show.items if item.effect == "palette"]
    return {"length_s": show.track["length_s"], "bpm": show.grid.bpm, "first_beat": show.grid.first_beat,
            "audio": audio.name, "audio_path": str(audio),
            "sections": sections, "unverified": unverified(rig.cal)}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="Eksport pokazu dla symulatora i lamp")
    parser.add_argument("show")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    export(args.show, args.out)
    print(f"Gotowe: {args.out}")


if __name__ == "__main__":
    main()
