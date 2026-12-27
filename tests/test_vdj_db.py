import pytest

import time

from lightshow.grid import Grid
from lightshow.vdj_db import find, load_grids


def test_find_with_a_cut_path_after_a_space_and_fast_for_an_unknown_one():
    grid = Grid(bpm=128.0, first_beat=0.0)
    paths = {f"h:\\ł{n:04d} " + "długi tytuł utworu ze znakami " * 5 + ".mp3": Grid(bpm=100.0 + n % 50, first_beat=0.0)
             for n in range(400)}
    target = "h:\\mashups\\" + "x" * 105 + " tail of the name.mp3"
    paths[target] = grid
    assert find(paths, target[:120].rstrip()) is grid           # the 120th character was a space
    unknown = "H:\\Nowe\\" + "nieznany utwór " * 10
    t = time.perf_counter()
    for _ in range(50):                                          # called on every frame of the lights
        assert find(paths, unknown[:120]) is None
    assert time.perf_counter() - t < 0.5

DB = """<?xml version="1.0" encoding="UTF-8"?>
<VirtualDJ_Database Version="2023">
 <Song FilePath="H:\\Pietro - NOKTURN (Extended).mp3" FileSize="1">
  <Scan Version="801" Bpm="0.468764" AltBpm="0.351565" />
  <Poi Pos="0.020317" Type="automix" Point="realStart" />
  <Poi Pos="0.028299" Type="beatgrid" />
 </Song>
 <Song FilePath="H:\\No grid &amp; no scan.mp3"><Infos SongLength="10" /></Song>
 <Song FilePath="H:\\Scan only.mp3"><Scan Bpm="0.5" /></Song>
 <Song FilePath="H:\\Broken.mp3"><Scan Bpm="0" /></Song>
</VirtualDJ_Database>
"""


@pytest.fixture
def grids(tmp_path):
    path = tmp_path / "database.xml"
    path.write_text(DB, encoding="utf-8")
    return load_grids(path)


def test_tempo_comes_from_seconds_per_beat_and_first_beat_from_the_beatgrid_marker(grids):
    g = grids[r"h:\pietro - nokturn (extended).mp3"]
    assert g.bpm == pytest.approx(60 / 0.468764)
    assert g.first_beat == pytest.approx(0.028299)


def test_songs_without_a_scan_or_with_a_bad_one_are_left_out(grids):
    assert len(grids) == 2
    assert find(grids, r"H:\Broken.mp3") is None


def test_scan_without_beatgrid_marker_starts_at_zero(grids):
    g = find(grids, r"H:\Scan only.mp3")
    assert g.bpm == pytest.approx(120.0) and g.first_beat == 0.0


def test_find_ignores_case_slashes_and_the_120_character_cut(grids, tmp_path):
    assert find(grids, "h:/PIETRO - nokturn (Extended).mp3") is not None
    long = "H:\\" + "x" * 150 + ".mp3"
    path = tmp_path / "long.xml"
    path.write_text(f'<VirtualDJ_Database><Song FilePath="{long}"><Scan Bpm="0.5" /></Song></VirtualDJ_Database>',
                    encoding="utf-8")
    assert find(load_grids(path), long[:120]) is not None


def test_letters_outside_ascii_match_whatever_virtualdj_sent_for_them(tmp_path):
    path = tmp_path / "pl.xml"
    path.write_text('<VirtualDJ_Database>'
                    '<Song FilePath="H:\\Sān-Z - Łódź Remix 1.mp3"><Scan Bpm="0.5" /></Song>'
                    '<Song FilePath="H:\\Sān-Z - Łódź Remix 2.mp3"><Scan Bpm="0.4" /></Song>'
                    '</VirtualDJ_Database>', encoding="utf-8")
    grids = load_grids(path)
    assert find(grids, "H:\\S?n-Z - ?\ufffdd? Remix 2.mp3").bpm == pytest.approx(150.0)
    assert find(grids, "H:\\Sn-Z - Ldz Remix 1.mp3").bpm == pytest.approx(120.0)
    assert find(grids, "H:\\S?n-Z - ?od? Remix 3.mp3") is None


def test_missing_database_gives_no_grids(tmp_path):
    assert load_grids(tmp_path / "nope.xml") == {}
