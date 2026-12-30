import json

import pytest

from lightshow.analysis import KINDS, Section, load_sections, save_manual, sections_for, track_slug
from lightshow.grid import Grid
from lightshow.vdj_db import Track, load_tracks

DB = """<VirtualDJ_Database>
 <Song FilePath="H:\\Zen.mp3">
  <Infos SongLength="200.5" />
  <Scan Bpm="0.46875" />
  <Poi Pos="0.0" Type="beatgrid" />
  <Poi Name="Break 1" Pos="90.0" Type="remix" />
  <Poi Name="End Break 1" Pos="120.0" Type="remix" />
 </Song>
</VirtualDJ_Database>"""


def track(breaks, bars=106, bpm=128.0):
    grid = Grid(bpm=bpm, first_beat=0.0)
    return Track(grid=grid, length_s=grid.seconds_at(bars + 1), breaks=[
        (grid.seconds_at(a), grid.seconds_at(b) if b else None) for a, b in breaks])


def spans(sections):
    return [(s.kind, s.start_bar, s.end_bar) for s in sections]


def test_database_gives_length_and_breaks(tmp_path):
    path = tmp_path / "db.xml"
    path.write_text(DB, encoding="utf-8")
    t = load_tracks(path)[r"h:\zen.mp3"]
    assert t.length_s == pytest.approx(200.5)
    assert t.breaks == [(90.0, 120.0)]
    assert t.grid.bpm == pytest.approx(128.0)


def test_break_ends_in_a_drop_with_a_build_before_it():
    # Break 1 at bar 49, End Break 1 at bar 65, 106 bars long.
    s = sections_for(track([(49, 65)]))
    assert spans(s) == [("intro", 1, 17), ("groove", 17, 49), ("break", 49, 57), ("build", 57, 65),
                        ("drop", 65, 81), ("groove", 81, 89), ("outro", 89, 107)]
    assert all(x.source == "vdj" for x in s)


def test_rough_markers_snap_to_four_bar_phrases():
    s = sections_for(track([(32.74, 66.0)], bars=108))
    assert ("break", 33, 57) in spans(s) and ("build", 57, 65) in spans(s) and ("drop", 65, 81) in spans(s)


def test_short_break_gets_a_short_build():
    s = sections_for(track([(81, 89)], bars=120))
    assert ("break", 81, 85) in spans(s) and ("build", 85, 89) in spans(s) and ("drop", 89, 105) in spans(s)


def test_track_without_markers_gets_intro_groove_outro_with_low_confidence():
    s = sections_for(track([], bars=96))
    assert spans(s) == [("intro", 1, 17), ("groove", 17, 81), ("outro", 81, 97)]
    assert all(x.confidence < 0.5 for x in s)


def test_sections_cover_the_track_without_gaps():
    s = sections_for(track([(9, 43)], bars=69))
    assert s[0].start_bar == 1 and s[-1].end_bar == 70
    assert all(a.end_bar == b.start_bar for a, b in zip(s, s[1:]))
    assert all(x.kind in KINDS for x in s)


def test_manual_sections_win_over_a_new_analysis(tmp_path):
    t = track([(49, 65)])
    mine = [Section("intro", 1, 33, 1.0, "manual"), Section("drop", 33, 107, 1.0, "manual")]
    save_manual(tmp_path, r"H:\Zen.mp3", mine)
    assert spans(load_sections(tmp_path, r"H:\Zen.mp3", t)) == [("intro", 1, 33), ("drop", 33, 107)]
    assert spans(load_sections(tmp_path, r"H:\Other.mp3", t))[0] == ("intro", 1, 17)


def test_slug_is_readable_and_unique():
    a, b = track_slug(r"H:\Piëtro - Zen (Extended).mp3"), track_slug(r"I:\Piëtro - Zen (Extended).mp3")
    assert a.startswith("pietro-zen-extended-") and a != b
    assert track_slug(r"h:/PIËTRO - zen (extended).MP3") == a


def test_a_late_drop_is_not_swallowed_by_the_outro():
    # A second break at 81-89: its drop runs on to the end of the track.
    s = sections_for(track([(49, 65), (81, 89)]))
    assert spans(s)[-3:] == [("break", 81, 85), ("build", 85, 89), ("drop", 89, 107)]


def test_outro_starts_on_a_phrase():
    s = sections_for(track([(33, 65)], bars=99))
    assert s[-1].kind == "outro" and (s[-1].start_bar - 1) % 4 == 0


def test_a_break_without_an_end_is_heard_not_guessed(tmp_path):
    """VirtualDJ marked where a break starts (bar 33), not where it ends: the bass comes back at 57, not 16 bars later."""
    grid = Grid(bpm=120.0, first_beat=0.0)
    low = [0.9] * 32 + [0.1] * 24 + [0.9] * 48
    energy = {"step": 0.25, "low": [v for v in low for _ in range(4)], "rms": [v for v in low for _ in range(4)]}
    t = Track(grid, 104 * 2.0, [(grid.seconds_at(33), None)], r"H:\\Open.mp3")
    heard, guessed = load_sections(tmp_path, t.path, t, energy), load_sections(tmp_path, t.path, t, None)
    assert [s.start_bar for s in heard if s.kind == "drop"] == [57] and [s.start_bar for s in guessed if s.kind == "drop"] == [49]
    assert heard[0].start_bar == 1 and heard[-1].end_bar == guessed[-1].end_bar
    closed = Track(grid, 104 * 2.0, [(grid.seconds_at(33), grid.seconds_at(49))], t.path)
    assert load_sections(tmp_path, t.path, closed, energy)[0].source == "vdj"
