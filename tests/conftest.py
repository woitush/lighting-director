"""The tests play in the made-up room of przyklad/ustawienia.json, with everything the settings can switch on switched on.

Its data folder is a new temporary one: no test reads or writes anybody's shows, settings or keys, and no test needs a lamp.
"""
import atexit
import copy
import json
import math
import os
from pathlib import Path
import shutil
import tempfile

import numpy  # noqa: F401  imported here first: background audio threads must never see it half-loaded
import pytest

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(tempfile.mkdtemp(prefix="lighting-director-test-"))
atexit.register(shutil.rmtree, OUT, ignore_errors=True)
os.environ["LIGHTSHOW_DATA"] = str(OUT)                       # before anything of lightshow is imported
for _name in ("LIGHTSHOW_SHOWS", "LIGHTSHOW_ANALYSIS", "LIGHTSHOW_FRAGMENTS", "LIGHTSHOW_URL"):
    os.environ.pop(_name, None)

EXAMPLE = json.loads((ROOT / "przyklad" / "ustawienia.json").read_text(encoding="utf-8"))
SETTINGS = EXAMPLE | {
    "output": dict.fromkeys(("stage", "hue", "govee", "home_assistant"), True),         # without artnet: one way to the stage
    "allow": dict.fromkeys(("strobe", "lasers", "fog"), True),
    "laser_looks": [{"laser": "laser_green", "channels": {str(n): 100 + n for n in range(1, 9)}},
                    {"laser": "laser_rgb", "channels": {str(n): 200 + n for n in range(1, 13)}}],
    # a made-up SoundSwitch venue: lamp numbers and positions as they could stand in somebody's project
    "soundswitch": {"project": str(OUT / "brak.ssproj"), "venue": "a1" * 16,
                    "lamps": {"par_rgb_a": [15], "par_rgb_b": [14], "par_rgb_c": [13], "par_rgb_d": [12], "par_rgbwauv_1": [19], "par_rgbwauv_2": [20],
                              "head_1": [31], "head_2": [29], "head_3": [32], "head_4": [33], "cob_1": [79, 80], "cob_2": [86, 87]},
                    "positions": {"0": ["Lewo", "left"], "1": ["Wachlarz", "fan"], "2": ["Prawo", "right"], "3": ["DJ", "dj"], "4": ["Skrzyżowane", "crossed"],
                                  "5": ["Środek", "center"], "6": ["Góra", "up"], "7": ["Dół", "down"]}},
}
(OUT / "ustawienia.json").write_text(json.dumps(SETTINGS, ensure_ascii=False), encoding="utf-8")
LIGHTS = EXAMPLE["home"]["lights"]
MOVE = Path(__file__).parent / "data" / "pokaz.json"          # a small show of a track that does not exist


@pytest.fixture(autouse=True)
def no_owner_files(tmp_path, monkeypatch):
    """No test sees the fragments and the learned style of another one, nor looks after anyone's shows."""
    from lightshow import fragments, moved
    monkeypatch.setattr(fragments, "FOLDER", tmp_path / "fragmenty")
    real = moved.look_after
    monkeypatch.setattr(moved, "look_after", lambda out, *rest, **more: [] if Path(out).resolve() == OUT.resolve() else real(out, *rest, **more))


@pytest.fixture
def rig():
    from lightshow.rig import Rig
    return Rig.load()


@pytest.fixture
def cal(rig):
    return copy.deepcopy(rig.cal)


@pytest.fixture
def locked(cal):
    """Lasers and fog that nobody has let into shows."""
    cal["fog"]["verified"], cal["lasers"]["approved"] = False, []
    return cal


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def normalize(v):
    n = math.sqrt(sum(x * x for x in v))
    return tuple(x / n for x in v)


def angle_deg(a, b):
    dot = sum(x * y for x, y in zip(normalize(a), normalize(b)))
    return math.degrees(math.acos(max(-1.0, min(1.0, dot))))
