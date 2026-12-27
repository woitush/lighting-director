"""Writes sim/test-vectors.json: fixture states -> DMX, with the values the JS
decoder must recover. sim/decode.test.mjs checks decode.js against them."""

import json
import random
from pathlib import Path

from conftest import normalize, sub
from lightshow.effects import FixtureState
from lightshow.engine import WHEEL_RGB, to_dmx
from lightshow.export import rig_json as rig_page

VECTORS = Path(__file__).resolve().parent.parent / "sim" / "test-vectors.json"


def _wheel_rgb(cal, rgb):
    wheel = cal["head"]["wheel"]
    name = min(wheel, key=lambda n: sum((a - b) ** 2 for a, b in zip(rgb, WHEEL_RGB[n])))
    return list(WHEEL_RGB[name])


def test_write_vectors(rig, cal):
    rnd = random.Random(7)
    vectors = []
    for _ in range(20):
        frame, expected = {}, {}
        for key, fx in rig.fixtures.items():
            if fx.kind in ("fog", "laser"):
                continue
            level = rnd.choice([0.0, rnd.random()])
            rgb = tuple(rnd.random() for _ in range(3))
            target = (rnd.uniform(0.3, 4.7), rnd.uniform(0.3, 3.7), rnd.uniform(0.0, 1.5))
            frame[key] = FixtureState(intensity=level, color=rgb, target=target)
            want = {"intensity": round(level * 255) / 255}
            if fx.kind in ("par", "par_uv"):
                want["color"] = [round(c * 255) / 255 for c in rgb]
            if fx.kind == "head":
                want["color"] = _wheel_rgb(cal, rgb)
                want["dir"] = list(normalize(sub(target, fx.pos)))
            expected[key] = want
        vectors.append({"dmx": list(to_dmx(frame, rig, cal)), "expected": expected})
    rig_json = {k: v for k, v in rig_page(rig, cal).items() if k in ("fixtures", "calibration")}
    VECTORS.write_text(json.dumps({"rig": rig_json, "vectors": vectors}), encoding="utf-8")
    assert len(vectors) == 20
