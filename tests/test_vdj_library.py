import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request

import pytest

from conftest import MOVE
from lightshow.analysis import track_slug
from lightshow.vdj_library import list_names, load_library, read_list, show_status

MAIN = """<?xml version="1.0" encoding="UTF-8"?>
<VirtualDJ_Database Version="2023">
 <Song FilePath="H:\\Kometa - ZABAWA.mp3" FileSize="1">
  <Tags Author="Kometa" Title="ZABAWA" Remix="Extended Mix" Genre="House" Year="2024" Key="8A" />
  <Infos SongLength="174.5" FirstSeen="1759000000" PlayCount="12" LastPlay="1797000000" />
  <Scan Bpm="0.4" Key="8A" />
  <Poi Pos="0.1" Type="beatgrid" />
 </Song>
 <Song FilePath="H:\\Saturn - Jak to leci.mp3" FileSize="1">
  <Infos SongLength="181.9" FirstSeen="1759949167" />
 </Song>
 <Song FilePath="I:\\Dup - Song.mp3" FileSize="1"><Infos FirstSeen="1" /></Song>
</VirtualDJ_Database>
"""
DOCS = """<?xml version="1.0" encoding="UTF-8"?>
<VirtualDJ_Database Version="2023">
 <Song FilePath="I:\\Dup - Song.mp3" FileSize="1"><Tags Author="Dup" Title="Song" /><Scan Bpm="0.5" /></Song>
 <Song FilePath="C:\\Users\\x\\Downloads\\Pluton - Track.mp3" FileSize="1"><Scan Bpm="0.5" /></Song>
</VirtualDJ_Database>
"""


@pytest.fixture
def dbs(tmp_path):
    a, b = tmp_path / "main.xml", tmp_path / "docs.xml"
    a.write_text(MAIN, encoding="utf-8")
    b.write_text(DOCS, encoding="utf-8")
    return [a, b]


@pytest.fixture
def docs(tmp_path):
    root = tmp_path / "VirtualDJ"
    (root / "Playlists").mkdir(parents=True)
    (root / "History").mkdir()
    (root / "Playlists" / "SOBOTA.m3u").write_text(
        "#EXTVDJ:<artist>Kometa</artist>\nH:\\Kometa - ZABAWA.mp3\nH:\\Not in db.mp3\n", encoding="utf-8")
    (root / "Playlists" / "Nowe.m3u").write_text("C:\\Users\\x\\Downloads\\Pluton - Track.mp3\n", encoding="utf-8")
    (root / "History" / "2026-01-03.m3u").write_text("H:\\Saturn - Jak to leci.mp3\n", encoding="utf-8")
    (root / "History" / "2026-01-10.m3u").write_text("H:\\Kometa - ZABAWA.mp3\n", encoding="utf-8")
    (root / "History" / "tracklist.txt").write_text("x", encoding="utf-8")
    return root


def by_path(rows):
    return {r["path"].lower(): r for r in rows}


def test_library_reads_both_databases_and_prefers_the_scanned_copy(dbs):
    rows = by_path(load_library(dbs))
    assert len(rows) == 4
    zabawa = rows[r"h:\kometa - zabawa.mp3"]
    assert (zabawa["artist"], zabawa["title"], zabawa["bpm"], zabawa["key"]) == ("Kometa", "ZABAWA (Extended Mix)", 150.0, "8A")
    assert (zabawa["play_count"], zabawa["last_play"], zabawa["first_seen"], zabawa["length_s"]) == (12, 1797000000, 1759000000, 174.5)
    assert zabawa["has_grid"] and zabawa["genre"] == "House" and zabawa["year"] == "2024"
    dup = rows[r"i:\dup - song.mp3"]
    assert dup["has_grid"] and dup["bpm"] == 120.0                      # the scanned copy from the second base
    assert rows[r"c:\users\x\downloads\pluton - track.mp3"]["has_grid"]


def test_library_names_come_from_the_file_when_tags_are_missing(dbs):
    saturn = by_path(load_library(dbs))[r"h:\saturn - jak to leci.mp3"]
    assert (saturn["artist"], saturn["title"]) == ("Saturn", "Jak to leci")
    assert saturn["bpm"] is None and not saturn["has_grid"] and saturn["play_count"] == 0 and saturn["last_play"] is None


def test_lists_reject_names_that_are_not_files_in_the_folder(docs):
    assert list_names(docs / "Playlists") == ["Nowe", "SOBOTA"]
    assert list_names(docs / "History", newest_first=True) == ["2026-01-10", "2026-01-03"]
    assert read_list(docs / "Playlists", "SOBOTA") == [r"H:\Kometa - ZABAWA.mp3", r"H:\Not in db.mp3"]
    for bad in ("../Playlists/SOBOTA", "nie ma", "", "tracklist"):
        with pytest.raises(ValueError):
            read_list(docs / "History", bad)


def test_show_status_kinds(tmp_path):
    shows = tmp_path / "shows"
    shows.mkdir()
    rec, plain = r"H:\Rec.mp3", r"H:\Plain.mp3"
    (shows / f"{track_slug(rec)}.json").write_text(json.dumps({"items": [{"layer": "reczne"}]}), encoding="utf-8")
    (shows / f"{track_slug(plain)}.json").write_text(json.dumps({"items": [{"layer": "auto"}]}), encoding="utf-8")
    assert show_status(rec, shows, True) == "nagrany"
    assert show_status(plain, shows, True) == "zapisany"
    assert show_status(r"H:\Gen.mp3", shows, True) == "wygenerowany"
    assert show_status(r"H:\None.mp3", shows, False) == "brak"


@pytest.fixture
def server(dbs, docs, tmp_path):
    from lightshow.live import Live, make_live_server
    from lightshow.rig import Rig
    from lightshow.show import load_show
    from lightshow.vdj_db import load_tracks
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    live.library_dbs, live.vdj_docs = dbs, docs
    live.tracks = {**load_tracks(dbs[1]), **load_tracks(dbs[0])}
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    srv = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", live
    live.stop()
    srv.shutdown()


def get(url):
    return json.loads(urllib.request.urlopen(url).read())


def test_http_library_and_list(server):
    base, live = server
    live.shows_dir.mkdir(parents=True, exist_ok=True)
    saved = live.shows_dir / f"{track_slug('I:/Dup - Song.mp3')}.json"
    saved.write_text(json.dumps({"items": [{"layer": "reczne"}]}), encoding="utf-8")
    edited = 1730000000
    os.utime(saved, (edited, edited))
    lib = get(base + "/editor/library")
    assert lib["playlists"] == ["Nowe", "SOBOTA"] and lib["history"] == ["2026-01-10", "2026-01-03"]
    rows = by_path(lib["tracks"])
    assert rows[r"h:\kometa - zabawa.mp3"]["show"] == "wygenerowany"
    assert rows[r"h:\kometa - zabawa.mp3"]["show_edited_at"] is None
    assert rows[r"h:\saturn - jak to leci.mp3"]["show"] == "brak"
    lst = get(base + "/editor/library/list?kind=playlist&name=SOBOTA")
    assert lst["paths"] == [r"H:\Kometa - ZABAWA.mp3", r"H:\Not in db.mp3"] and lst["missing"] == [r"H:\Not in db.mp3"]
    for query in ("kind=playlist&name=..%5CHistory%5C2026-01-10", "kind=nope&name=SOBOTA", "kind=history&name=x"):
        with pytest.raises(urllib.error.HTTPError) as bad:
            get(base + "/editor/library/list?" + query)
        assert bad.value.code == 400


def test_state_of_a_track_without_beat_grid_is_a_clear_404(server):
    base, _ = server
    with pytest.raises(urllib.error.HTTPError) as no_grid:
        get(base + "/editor/state?path=" + urllib.parse.quote(r"H:\Saturn - Jak to leci.mp3"))
    assert no_grid.value.code == 404
    assert "siatki" in json.loads(no_grid.value.read())["error"]


def test_history_in_year_folders_is_listed_newest_first_and_readable(docs):
    (docs / "History" / "2025").mkdir()
    (docs / "History" / "2025" / "2025-06-14.m3u").write_text("H:\\Saturn - Jak to leci.mp3\n", encoding="utf-8")
    assert list_names(docs / "History", newest_first=True) == ["2026-01-10", "2026-01-03", "2025/2025-06-14"]
    assert read_list(docs / "History", "2025/2025-06-14") == [r"H:\Saturn - Jak to leci.mp3"]


def test_multiline_extvdj_tags_are_not_taken_for_paths(docs):
    (docs / "Playlists" / "multi.m3u").write_text(
        "#EXTVDJ:<artist>A\n</artist><title>B - Zielony Walec</title>\nH:\\A - B.mp3\n", encoding="utf-8")
    assert read_list(docs / "Playlists", "multi") == [r"H:\A - B.mp3"]


def test_odd_numbers_in_the_database_become_empty(tmp_path):
    db = tmp_path / "odd.xml"
    db.write_text('<VirtualDJ_Database><Song FilePath="H:\\\\X - Y.mp3"><Infos SongLength="nan" PlayCount="inf" '
                  'FirstSeen="-inf" /><Scan Bpm="inf" /></Song></VirtualDJ_Database>', encoding="utf-8")
    (row,) = load_library([db])
    assert row["length_s"] is None and row["play_count"] == 0 and row["first_seen"] is None
    assert row["bpm"] is None and row["has_grid"] is False
    json.dumps(row, allow_nan=False)


def test_library_is_read_without_holding_the_lights(server, monkeypatch):
    import lightshow.vdj_library as lib
    base, live = server
    real, held = lib.load_library, []
    def spy(paths):
        free = live.lock.acquire(blocking=False)
        if free:
            live.lock.release()
        held.append(not free)
        return real(paths)
    monkeypatch.setattr(lib, "load_library", spy)
    get(base + "/editor/library")
    assert held == [False]


def test_a_database_being_written_keeps_the_last_library(server, monkeypatch):
    import xml.etree.ElementTree as ET
    import lightshow.vdj_library as lib
    base, live = server
    first = get(base + "/editor/library")
    live._library_at -= 60
    def broken(paths):
        raise ET.ParseError("no element found")
    monkeypatch.setattr(lib, "load_library", broken)
    assert get(base + "/editor/library")["tracks"] == first["tracks"]


# ---- a disk that comes later: the program was started before H: was there, and knew 255 tracks of 2395 all day

def late_live(dbs, tmp_path):
    from lightshow.live import Live
    from lightshow.rig import Rig
    from lightshow.show import load_show
    rig = Rig.load()
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    live.library_dbs = dbs
    live.shows_dir, live.analysis_dir = tmp_path / "shows", tmp_path / "analysis"
    return live


SONG = r"H:\Kometa - ZABAWA.mp3"


def test_a_disk_that_comes_later_brings_its_tracks(dbs, tmp_path):
    hidden = dbs[0].rename(tmp_path / "away.xml")
    live = late_live(dbs, tmp_path)
    assert live.refresh_tracks() and live.dbs_away == [dbs[0]]
    assert SONG.lower() not in live.tracks and live._find(SONG) is None and live._track_show(SONG) is None
    hidden.rename(dbs[0])
    assert live.refresh_tracks() and live.dbs_away == []
    assert live.tracks[SONG.lower()].path == SONG and live._find(SONG).bpm == 150.0
    assert SONG not in live.track_shows                                   # "no show" is forgotten: it is made again
    assert not live.refresh_tracks()                                      # nothing new: nothing is read again


def test_a_disk_that_goes_away_keeps_its_tracks(dbs, tmp_path):
    live = late_live(dbs, tmp_path)
    live.refresh_tracks()
    dbs[0].unlink()
    assert not live.refresh_tracks()
    assert SONG.lower() in live.tracks and live.dbs_away == [dbs[0]]


def test_a_track_scanned_in_virtualdj_meanwhile_gets_its_grid(dbs, tmp_path):
    live = late_live(dbs, tmp_path)
    live.refresh_tracks()
    quiet = r"h:\saturn - jak to leci.mp3"
    assert quiet not in live.tracks
    text = dbs[0].read_text(encoding="utf-8")
    dbs[0].write_text(text[:len(text) // 2], encoding="utf-8")            # caught while VirtualDJ writes it
    assert not live.refresh_tracks() and SONG.lower() in live.tracks
    dbs[0].write_text(text.replace('FirstSeen="1759949167" />', 'FirstSeen="1759949167" /><Scan Bpm="0.5" />'), encoding="utf-8")
    assert live.refresh_tracks() and live.tracks[quiet].grid.bpm == 120.0


def test_the_library_window_says_which_disk_is_away_and_keeps_its_tracks(server):
    base, live = server
    first = get(base + "/editor/library")
    assert first["away"] == []
    live._library_at -= 60
    live.library_dbs[0].unlink()
    again = get(base + "/editor/library")
    assert len(again["tracks"]) == len(first["tracks"]) and again["away"] == [str(live.library_dbs[0])]


def test_a_track_whose_file_is_gone_is_marked(server, tmp_path):
    base, live = server
    song = tmp_path / "Here - Song.mp3"
    song.write_bytes(b"x")
    text = live.library_dbs[1].read_text(encoding="utf-8")
    live.library_dbs[1].write_text(text.replace("</VirtualDJ_Database>", f'<Song FilePath="{song}"><Scan Bpm="0.5" /></Song></VirtualDJ_Database>'), encoding="utf-8")
    rows = by_path(get(base + "/editor/library")["tracks"])
    assert rows[str(song).lower()]["gone"] is False and rows[r"i:\dup - song.mp3"]["gone"] is True


def test_the_last_ten_sessions_come_with_the_library(server):
    base, live = server
    for day in range(1, 13):
        (live.vdj_docs / "History" / f"2026-11-{day:02}.m3u").write_text(f"H:\\N{day} - S.mp3\nH:\\Kometa - ZABAWA.mp3\n", encoding="utf-8")
    (live.vdj_docs / "History" / "2026-11-30.m3u").write_text("", encoding="utf-8")       # a day with nothing played
    lib = get(base + "/editor/library")
    names = [s["name"] for s in lib["sessions"]]
    assert names == [f"2026-11-{d:02}" for d in range(12, 2, -1)]
    assert lib["sessions"][0]["paths"] == [r"H:\N12 - S.mp3", r"H:\Kometa - ZABAWA.mp3"]
