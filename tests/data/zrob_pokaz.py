"""Writes pokaz.json, the show the tests start with: a made-up track at 140 BPM, a little of every effect."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from lightshow.palettes import PALETTES

PARS = ["par_rgbwauv_1", "par_rgbwauv_2", "par_rgb_a", "par_rgb_b", "par_rgb_c", "par_rgb_d"]
HEADS, COBS = ["head_1", "head_2", "head_3", "head_4"], ["cob_1", "cob_2"]
PARTS = [(1.01, "Deep Red"), (9, "Pink Teal Split"), (17, "Ice Blue"), (33, "Warm Amber"), (41, "Red Blue Split"), (57, "Violet Orange"),
         (73, "Lime Magenta"), (89, "Cyan White"), (105, "Ice Blue")]
END = 128
items = []


def put(effect, start, end, **params):
    items.append({"layer": "auto", "effect": effect, "start_bar": float(start), "end_bar": float(end), "params": params})


for (start, name), (end, _) in zip(PARTS, [*PARTS[1:], (END, "")]):
    put("palette", start, end, label=name, **PALETTES[name])
    if start in (9, 41, 57, 89):                                         # the louder parts: turning heads and a flash to begin with
        put("circle", start, end, colors=PALETTES[name]["head_colors"], levels=[0.75] * 4)
        put("hit", start, start + 0.125, fixtures=[*PARS, *COBS], level=0.95, color="#ffffff")
        put("spot", start, start + 0.125, heads=HEADS, target="up", level=0.9, color="#ffffff")
for start in (40.5, 88.5):
    put("strobe", start, start + 0.15, fixtures=[*PARS, *COBS], level=1.0, color="#ffffff", hz=8)
    put("blackout", start + 0.25, start + 0.5)
for n, laser in enumerate(("laser_rgb", "laser_green")):
    put("laser", 45 + 48 * n, 45.25 + 48 * n, laser=laser, level=0.35, color="#ff1111")
items.sort(key=lambda i: i["start_bar"])
(Path(__file__).parent / "pokaz.json").write_text(json.dumps(
    {"track": {"path": "H:\\Zespol Probny - Utwor (Remix).mp3", "length_s": 200.0}, "bpm": 140, "first_beat": 0.07, "items": items},
    indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
