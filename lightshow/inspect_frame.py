"""Explain one simulated fixture at a point in the editor's timeline."""

from dataclasses import asdict, replace
import math

from .engine import render


def inspect_frame(show, rig, bar, key=None, hidden=None):
    if not math.isfinite(bar) or bar < 1:
        raise ValueError("podaj takt od 1")
    if hidden not in (None, "auto", "import"):
        raise ValueError("nieznana warstwa")
    fixtures = [{"key": f.key, "kind": f.kind, "address": f.start} for f in rig.fixtures.values()]
    if not fixtures:
        raise ValueError("nie ma lamp sceny w tym układzie")
    key = key or fixtures[0]["key"]
    if key not in rig.fixtures:
        raise ValueError("nieznana lampa")
    items = show.items
    track = show.track
    if hidden == "auto":
        track = track | {"auto_mute": True, "sense": False}
    elif hidden == "import":
        items = [item for item in items if item.effect != "fragment"
                 and item.params.get("lane") != "Z SoundSwitcha"]
    show = replace(show, items=items, track=track)
    trace = []
    frame = render(show, rig, show.grid.seconds_at(bar), trace=(key, trace))
    return {"bar": bar, "key": key, "fixtures": fixtures, "trace": trace,
            "fixture": asdict(frame[key]), "scene": {name: asdict(value) for name, value in frame.items()}}
