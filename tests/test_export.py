import json
import math

import pytest

from conftest import MOVE
from lightshow.export import export, unverified
from lightshow.grid import Grid
from lightshow.show import Item, Show, save_show


@pytest.fixture(scope="module")
def exported(tmp_path_factory):
    out = tmp_path_factory.mktemp("move")
    show = json.loads(MOVE.read_text(encoding="utf-8"))
    show["track"]["path"] = str(MOVE)                   # the export only looks whether the track is there
    (out / "pokaz.json").write_text(json.dumps(show), encoding="utf-8")
    export(out / "pokaz.json", out)
    return out


def test_export_frame_count_and_content(exported):
    data = (exported / "frames.bin").read_bytes()
    assert len(data) == math.ceil(200.0 * 40) * 512
    i = int(Grid(140, 0.07).seconds_at(41.5) * 40)
    assert data[i * 512] > 0                            # PAR a lit in the drop


def test_export_marks_unverified_calibration(exported):
    assert json.loads((exported / "meta.json").read_text(encoding="utf-8"))["unverified"] == []    
    assert unverified({"assign": {"verified": False}, "head": {"verified": True}, "cob": {}}) == ["assign", "cob"]


def test_export_meta_and_rig(exported):
    meta = json.loads((exported / "meta.json").read_text(encoding="utf-8"))
    assert meta["fps"] == 40 and meta["bpm"] == 140
    assert {"bar": pytest.approx(41.0, abs=1e-3), "label": "Red Blue Split"} in meta["sections"]
    rig = json.loads((exported / "rig.json").read_text(encoding="utf-8"))
    par = next(f for f in rig["fixtures"] if f["key"] == "par_rgb_a")
    assert par["channels"]["intensity"] == 1 and par["kind"] == "par"


def test_export_refuses_show_breaking_strobe_limits(tmp_path):
    show_path = tmp_path / "s.json"
    save_show(Show({"path": str(MOVE), "length_s": 1.0}, Grid(120, 0.0),
                   [Item("auto", "strobe", 1, 9, {"fixtures": ["cob_1"]})]), show_path)
    with pytest.raises(ValueError, match="strobo"):
        export(show_path, tmp_path / "o")


def test_export_fails_clearly_when_audio_missing(tmp_path):
    show_path = tmp_path / "s.json"
    save_show(Show({"path": r"H:\nie-ma.mp3", "length_s": 1.0}, Grid(120, 0.0),
                   [Item("auto", "hit", 1, 2, {"fixtures": ["cob_1"]})]), show_path)
    with pytest.raises(FileNotFoundError, match="nie-ma"):
        export(show_path, tmp_path / "o")
