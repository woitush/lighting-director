"""A show finds its track after the file was moved or renamed, never the wrong one, and is put aside once a day."""
from datetime import date, timedelta
import json
from pathlib import Path
import zipfile

import pytest

from lightshow import moved
from lightshow.analysis import track_slug
from lightshow.grid import Grid
from lightshow.vdj_db import Track, _norm


@pytest.fixture
def place(tmp_path):
    class Place:
        shows, analysis, music = tmp_path / "shows" / "tracks", tmp_path / "analysis", tmp_path / "muzyka"
        out, tracks = tmp_path, {}

        def file(self, name, content=b"a" * 300_000):
            path = self.music / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            return str(path)

        def in_vdj(self, path, bpm=128.0, first=0.5):
            self.tracks[_norm(path)] = Track(Grid(bpm=bpm, first_beat=first), 200.0, [], path)
            return path

        def show(self, path, end=".json", **more):
            target = self.shows / f"{track_slug(path)}{end}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps({"track": {"path": path, "style": "mój"}, "bpm": 128.0, "first_beat": 0.5, "items": [{"effect": "hit"}]} | more, ensure_ascii=False), encoding="utf-8")
            return target

        def go(self):
            return moved.reunite(self.shows, self.analysis, self.tracks)

        def of(self, path):
            file = self.shows / f"{track_slug(path)}.json"
            return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else None
    return Place()


def _move(path, new):
    Path(new).parent.mkdir(parents=True, exist_ok=True)
    Path(path).rename(new)
    return str(new)


def test_the_show_follows_a_moved_track_with_all_that_belongs_to_it(place):
    old = place.in_vdj(place.file("Stare/Kąt - Żółw.mp3"))
    text = place.show(old).read_text(encoding="utf-8")
    place.show(old, ".proposal.json")
    note = place.shows / "przed" / f"{track_slug(old)}.json"
    note.parent.mkdir()
    note.write_text(json.dumps({"path": old, "since": "2026-12-28T01:00", "show": text, "sections": None, "plain": json.loads(text)}), encoding="utf-8")
    place.analysis.mkdir()
    (place.analysis / f"{track_slug(old)}.sections.json").write_text(json.dumps({"track": old, "sections": [{"kind": "drop"}]}), encoding="utf-8")
    assert place.go() == []                                        # nothing moved: only what the file looks like is noted
    new = place.in_vdj(_move(old, place.music / "Nowe" / "Kąt - Żółw.mp3"))
    assert place.go() == [(old, new)]
    assert place.of(new) == place.of(old) | {"track": {"path": new, "style": "mój"}} and place.of(old) is not None
    slug = track_slug(new)
    assert json.loads((place.shows / f"{slug}.proposal.json").read_text(encoding="utf-8"))["track"]["path"] == new
    assert json.loads((place.analysis / f"{slug}.sections.json").read_text(encoding="utf-8"))["track"] == new
    moved_note = json.loads((place.shows / "przed" / f"{slug}.json").read_text(encoding="utf-8"))
    assert moved_note["path"] == moved_note["plain"]["track"]["path"] == json.loads(moved_note["show"])["track"]["path"] == new
    assert place.go() == []                                        # once


def test_a_proposal_for_the_moved_show_can_still_be_accepted(place):
    import hashlib
    sha = lambda file: hashlib.sha1(file.read_bytes()).hexdigest()
    old = place.in_vdj(place.file("a.mp3"))
    saved = place.show(old)
    place.show(old, ".proposal.json", track={"path": old, "proposal": {"base": sha(saved), "note": "x"}})
    place.go()
    new = place.in_vdj(_move(old, place.music / "Nowe" / "a.mp3"))
    assert place.go() == [(old, new)]
    made = json.loads((place.shows / f"{track_slug(new)}.proposal.json").read_text(encoding="utf-8"))["track"]["proposal"]
    assert made == {"base": sha(place.shows / f"{track_slug(new)}.json"), "note": "x"}


def test_a_renamed_track_is_known_by_its_music(place):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old); place.go()
    place.in_vdj(place.file("inny.mp3", b"b" * 300_000))           # as long, but other music
    new = place.in_vdj(_move(old, place.music / "Artysta - Tytuł.mp3"))
    assert place.go() == [(old, new)]


def test_new_tags_or_never_seen_before_needs_the_same_name_and_grid(place):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old)                                                # moved before the program ever looked
    Path(old).unlink()
    other = place.in_vdj(place.file("Nowe/a.mp3", b"c" * 310_000), bpm=126.0)
    assert place.go() == [] and place.of(other) is None            # the same name with another beat is another track
    place.in_vdj(other)
    assert place.go() == [(old, other)]


def test_moved_twice_the_latest_work_follows(place):
    import os
    first = place.in_vdj(place.file("a.mp3"))
    os.utime(place.show(first, items=["dawne"]), (1e9, 1e9)); place.go()
    second = place.in_vdj(_move(first, place.music / "z" / "a.mp3")); place.go()
    place.show(second, items=["nowe"]); place.go()                 # he went on working on it there
    third = place.in_vdj(_move(second, place.music / "b" / "a.mp3"))
    assert place.go() == [(second, third)] and place.of(third)["items"] == ["nowe"]


def test_two_that_fit_are_none(place):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old); place.go(); Path(old).unlink()
    for folder in ("x", "y"):
        place.in_vdj(place.file(f"{folder}/a.mp3"))
    assert place.go() == [] and len(list(place.shows.glob("*.json"))) == 1


def test_a_show_he_already_has_there_is_not_touched(place):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old); place.go()
    new = place.in_vdj(_move(old, place.music / "Nowe" / "a.mp3"))
    place.show(new, items=[])
    assert place.go() == [] and place.of(new)["items"] == []


def test_an_unplugged_disk_is_not_a_move(place, monkeypatch):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old); place.go(); Path(old).unlink()
    place.in_vdj(place.file("kopia/a.mp3"))
    monkeypatch.setattr(moved, "_there", lambda path: False)
    assert place.go() == []


def test_the_same_place_under_another_drive_letter_is_the_same_disk(place, monkeypatch):
    here = place.in_vdj(place.file("a.mp3"))
    old = "Q:" + here[2:]
    place.show(old)
    assert place.go() == [(old, here)]


def test_a_broken_show_or_index_stops_nothing(place):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old)
    (place.shows / "zly-000000.json").write_text("{", encoding="utf-8")
    (place.shows / "lista-000000.json").write_text("[]", encoding="utf-8")
    (place.shows.parent / "gdzie-utwory.json").write_text(json.dumps({track_slug(old): 5}), encoding="utf-8")
    place.go()
    (place.shows.parent / "gdzie-utwory.json").write_text("{", encoding="utf-8")
    assert place.go() == [] and json.loads((place.shows.parent / "gdzie-utwory.json").read_text(encoding="utf-8"))
    said = []
    moved.look_after(place.out, place.shows, place.analysis, None, said.append)      # no database at all
    assert len(said) <= 1


def test_a_failure_half_way_leaves_nothing_behind(place, monkeypatch):
    old = place.in_vdj(place.file("a.mp3"))
    place.show(old); place.show(old, ".proposal.json"); place.go()
    new = place.in_vdj(_move(old, place.music / "Nowe" / "a.mp3"))
    real = moved._write
    def full(file, data):
        if file.name == f"{track_slug(new)}.json":
            raise OSError("dysk pełny")
        real(file, data)
    monkeypatch.setattr(moved, "_write", full)
    assert place.go() == [] and len(list(place.shows.glob("*.json"))) == 2
    monkeypatch.setattr(moved, "_write", real)
    assert place.go() == [(old, new)]


def test_one_zip_a_day_when_something_changed(place):
    path = place.file("a.mp3")
    saved = place.show(path)
    (place.out / "static-looks.json").write_text("{}", encoding="utf-8")
    (place.out / "prywatne").mkdir(); (place.out / "prywatne" / "ha.json").write_text("tajne", encoding="utf-8")
    day = date(2026, 12, 1)
    aside = lambda n: moved.put_aside(place.out, place.shows, place.analysis, day + timedelta(days=n))
    first = aside(0)
    with zipfile.ZipFile(first) as made:
        assert made.read(f"shows/tracks/{saved.name}") == saved.read_bytes() and "static-looks.json" in made.namelist()
        assert not any("ha.json" in name or "prywatne" in name for name in made.namelist())
    assert aside(0) is None and aside(1) is None                   # the same day, and a day without changes
    for n in range(2, 40):
        saved.write_text(saved.read_text(encoding="utf-8") + " ", encoding="utf-8")
        assert aside(n)
    assert len(list((place.out / "kopie").iterdir())) == moved.KEPT


def test_no_shows_no_zip(place):
    assert moved.put_aside(place.out, place.shows, place.analysis) is None and not (place.out / "kopie").exists()
