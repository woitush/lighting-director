"""SoundSwitch shows as fragments: read exactly, played exactly, still blocks you can cut, move and copy."""
import struct

import pytest

from lightshow import fragments, ss_import
from lightshow.agent import Agent
from lightshow.editor import EditorError
from lightshow.engine import render
from lightshow.grid import Grid
from lightshow.proposals import Library
from lightshow.show import Item, validate
from test_blocks import OTHER, PATH, ed  # noqa: F401  (ed is a fixture)

GRID = Grid(bpm=120.0, first_beat=0.0)                                   # a bar is 2 s
MARK = struct.pack("<I", 0x80808080)
I = lambda *v: struct.pack(f"<{len(v)}I", *v)


def points(*p):
    return I(len(p)) + b"".join(struct.pack("<IIIIB", 2, t, t, round(v * 0xFFFFFFFF), 0) for t, v in p)


def tail(colors=(), cues=(), strobe=(), moves=()):
    out = MARK + I(1, len(colors)) + b"".join(I(1, 2, 1, a, b, 0xFF000000 | x, 0, 0xFF000000 | y, 0) for a, b, x, y in colors)
    out += MARK + I(2, 1, 1) + bytes(16) + I(5) + I(len(cues)) + b"".join(I(1, 1, t, 1, n) for t, n in cues)
    return out, MARK + I(1, len(strobe)) + b"".join(struct.pack("<5Idd", 1, 1, 1, a, b, 10, 90) for a, b in strobe), \
        MARK + I(1, 1, len(moves)) + b"".join(struct.pack("<2I4d5B6I", 0, 2, .2, .2, .5, .5, 0, 0, 0, 0, 0, a, b, 0x80000001, n, 1, 9) for a, b, n in moves)


def lamp(number, level, own, parent=1, **more):
    a, b, c = tail(**more)
    return I(number, 4, 1, 1, 0) + points(*level) + I(0xFFFFFFFF, 1, 1, len(own)) + b"".join(I(1, 1, x, y) for x, y in own) + I(parent) + a + b + MARK + I(1, 0) + c


def ssfile(lamps, level, **more):
    a, b, c = tail(**more)
    venue = lambda guid, body, n: I(4) + bytes.fromhex(guid) + I(3, n) + body
    data = ss_import.MAGIC + I(3, 0, 0, 12) + I(2) + venue(ss_import.VENUE, b"".join(lamps), len(lamps)) + I(1, 0) + venue("00" * 16, b"", 0)
    return data + I(1, 0, 1, 1, 1) + struct.pack("<Id", 0, 120.0) + b"\x01\x01" + I(1, 0) + I(2, 4, 1, 1, 0) + points(*level) + I(2, 1, 0, 0) + a + b + I(0) + c


SHOW = ssfile([lamp(12, [(4000, 1), (6000, 0), (6000, 0.5), (8000, 0.5)], [(4000, 8000)], colors=[(4000, 8000, 0xFF0000, 0x0000FF)]),
               lamp(13, [], []), lamp(29, [], []), lamp(79, [(0, 0.2), (20000, 0.2)], [(0, 20000)]), lamp(80, [(0, 0), (20000, 1)], [(0, 20000)])],
              [(0, 0.8), (20000, 0.8)], colors=[(0, 20000, 0x00FF00, 0x00FF00)], cues=[(0, 6), (8000, 3)], strobe=[(2000, 12000), (13000, 15000)],
              moves=[(8000, 12000, 0)])


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(fragments, "FOLDER", tmp_path / "fragmenty")


def test_the_file_is_read_to_the_last_entry():
    s = ss_import.parse(SHOW)
    assert s["bpm"] == 120 and list(s["lamps"]) == [12, 13, 29, 79, 80]
    assert s["lamps"][12]["own"] == [(4000, 8000)] and s["lamps"][12]["color"] == [(4000, 8000, "#ff0000", "#0000ff")]
    assert s["all"]["cues"] == [(0, 6), (8000, 3)] and [q[:2] for q in s["all"]["strobe"]] == [(2000, 12000), (13000, 15000)]
    assert s["all"]["moves"] == [(8000, 12000, 0)]
    for wrong in (b"", b"nic", SHOW[:200], SHOW.replace(bytes.fromhex(ss_import.VENUE), bytes(16))):
        with pytest.raises((ValueError, struct.error)):
            ss_import.parse(wrong)


def test_a_lamp_follows_its_own_curve_only_where_it_has_one():
    lamps = ss_import.to_fragment(ss_import.parse(SHOW), "x", GRID)["lamps"]
    for part in lamps.values():
        part["at"], part["from"] = [p[0] for p in part["level"]], [c[0] for c in part["color"]]
    level = lambda key, bar: fragments.level_at(lamps[key], bar)
    a = "par_rgb_d"
    assert [level(a, b) for b in (2, 3, 3.5, 3.999, 4, 4.5, 5.001)] == pytest.approx([0.8, 1, 0.5, 0.001, 0.5, 0.5, 0.8], abs=0.002)
    assert fragments.color_at(lamps[a], 2) == (0, 1, 0) and fragments.color_at(lamps[a], 4) == pytest.approx((0.5, 0, 0.5), abs=0.01)
    assert level("par_rgb_c", 4) == pytest.approx(0.8)                    # it has none of its own
    assert level("cob_1", 1.5) == pytest.approx(0.2, abs=0.001) and level("cob_1", 6) == pytest.approx(0.5, abs=0.001)   # the brighter of two cells


def put(ed, start=33, end=41, from_bar=1.0, name="proba"):
    import json
    fragments.FOLDER.mkdir(parents=True, exist_ok=True)
    piece = ss_import.to_fragment(ss_import.parse(SHOW), "x", GRID)
    (fragments.FOLDER / f"{name}.json").write_text(json.dumps(piece), encoding="utf-8")
    ed.show(PATH).items.append(Item("reczne", "fragment", start, end, {"fragment": name, "from_bar": from_bar, "lane": "Rec 2", "label": "x"}))
    return len(ed.show(PATH).items) - 1


def light(ed, bar, key="par_rgb_d", path=PATH):
    show = ed.show(path)
    state = render(show, ed.live.rig, show.grid.seconds_at(bar))[key]
    return round(state.intensity, 3), tuple(round(c, 2) for c in state.color)


def test_a_block_plays_it_from_where_it_was_taken(ed):
    put(ed, 33, 41, from_bar=1.0)
    assert light(ed, 34)[0] == pytest.approx(0.8) and light(ed, 35.5)[0] == pytest.approx(0.5, abs=0.01)   # bars 2 and 3.5 of the source
    assert validate(ed.show(PATH), ed.live.rig) == []


def test_cut_trimmed_moved_and_copied_it_plays_on(ed):
    n = put(ed)
    bars = [33.1, 34.7, 35.2, 35.9, 36.4, 38.0, 40.9]
    before = [light(ed, b) for b in bars]
    ed.split_items(PATH, [n], 35.5)
    assert [light(ed, b) for b in bars] == before
    ed.undo(PATH)
    ed.move_item(PATH, n, 35, 41)                                         # its beginning trimmed
    assert [light(ed, b) for b in bars[2:]] == before[2:]
    ed.move_item(PATH, n, 45, 51)                                         # moved whole
    assert [light(ed, b + 10) for b in bars[2:]] == before[2:]
    ed.copy_items(PATH, [n]); ed.paste_items(OTHER, 45)
    assert [light(ed, b + 10, path=OTHER) for b in bars[2:]] == before[2:]


@pytest.mark.parametrize("tag", ["SOUNDSWITCH_ID\0{%s}", "SOUNDSWITCH_ID\0%s"])
@pytest.mark.parametrize("code", ["latin-1", "utf-16-le"])
def test_the_number_of_the_show_is_in_the_music_file(tmp_path, tag, code):
    number, song = "20fda8ad-a874-4776-bc58-3a66047059c7", tmp_path / "a.mp3"
    song.write_bytes(b"ID3\x03\x00\x00\x00\x00\x10\x00TXXX" + (tag % number).encode(code) + bytes(3000))
    assert ss_import.song_id(str(song)) == number.upper()
    song.write_bytes(b"ID3" + bytes(3000))
    with pytest.raises(ValueError, match="nie ma pokazu"):
        ss_import.song_id(str(song))


def test_the_music_before_bar_1_has_its_light_too(ed):
    import json
    late = Grid(bpm=120.0, first_beat=10.0)                               # bar 1 is 10 s into the file
    piece = ss_import.to_fragment(ss_import.parse(SHOW), "x", late)
    assert piece["lamps"]["par_rgb_d"]["level"][0][0] == -4               # the file's beginning, five bars earlier
    fragments.FOLDER.mkdir(parents=True, exist_ok=True)
    (fragments.FOLDER / "proba.json").write_text(json.dumps(piece), encoding="utf-8")
    from lightshow.show import Show
    block = Item("reczne", "fragment", 1, 9, {"fragment": "proba", "from_bar": 1.0})
    accent = Item("reczne", "hit", 1, 2, {"fixtures": ["par_rgb_c"], "level": 1.0})
    level = lambda s, *items: [round(render(Show({"path": PATH}, late, list(items)), ed.live.rig, s)[k].intensity, 2) for k in ("par_rgb_d", "par_rgb_c")]
    assert level(2, block, accent) == [0.8, 0.8] and level(5, block, accent)[0] == 0.5 and level(10.1, block, accent)[1] == 1.0
    assert level(2, Item("reczne", "fragment", 3, 9, block.params)) == [0, 0]      # a block that starts later waits


def test_a_missing_fragment_never_stops_the_lights(ed):
    ed.show(PATH).items.append(Item("reczne", "fragment", 33, 41, {"fragment": "nie-ma", "lane": "Rec 2"}))
    light(ed, 35)
    assert "nie ma pliku" in validate(ed.show(PATH), ed.live.rig)[0]
    assert fragments.load("../../etc") is None and ed.state(PATH)["items"][-1]["lamps"] == []


def test_the_import_is_a_proposal_within_the_strobe_rules(ed, tmp_path, monkeypatch):
    monkeypatch.setattr(ss_import, "song_id", lambda path: "X")
    (tmp_path / "{X}.ssfile").write_bytes(SHOW)
    lib = Library(ed.live.tracks, ed.live.shows_dir, ed.live.analysis_dir, ed.live.rig, ed.live.autoloops.bank)
    done = ss_import.import_show(lib, PATH, tmp_path)
    assert done["ok"], done["errors"]
    assert done["strobe_was_s"] == 12 and done["strobe_now_s"] <= 2
    show = lib.proposal_show(PATH)
    assert not lib._saved(PATH).is_file() and validate(show, ed.live.rig) == []
    parts = [i for i in show.items if i.effect == "fragment"]
    assert [i.start_bar for i in parts] == [s["start_bar"] for s in show.track["sections"]] and all(i.params["from_bar"] == i.start_bar for i in parts)
    heads = [(i.params["label"], i.params["position"], i.params["motion"]) for i in show.items if i.effect == "move" and i.layer == "reczne"]
    assert heads[0] == ("Góra", "up", "stop") and heads[1] == ("DJ + ruch", "dj", "circle") and heads[2][2] == "stop"
    lib.accept(PATH); ed.live.forget_track(PATH)
    assert ed.state(PATH)["lanes"][0]["name"] == "Z SoundSwitcha"
    ed.press(PATH, "a", 20, True, "Rec 2"); ed.stop(PATH, 24)
    with pytest.raises(ValueError, match="własne klocki"):
        ss_import.import_show(lib, PATH, tmp_path)
