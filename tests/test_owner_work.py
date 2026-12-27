"""The owner's work is never lost or changed behind their back: failed reads and writes, an agent working beside them."""
import copy
import json
import os
import threading
import urllib.error
import urllib.request

import pytest

from lightshow import fragments, ss_import
from lightshow.analysis import Section, _manual_path, load_sections, save_manual, track_slug
from lightshow.editor import EditorError
from lightshow.live import make_live_server
from lightshow.proposals import by_agent
from lightshow.show import Item, load_show, save_show
from lightshow.vdj_follow import Follower
from test_blocks import OTHER, PATH, ed, mine, record  # noqa: F401  (ed is a fixture)
from test_ss_import import SHOW, light


def on_disk(ed, path=PATH):
    """The bytes of everything kept about a track."""
    folder, slug = ed.live.shows_dir, track_slug(path)
    files = (folder / f"{slug}.json", ed.live.analysis_dir / f"{slug}.sections.json")
    return [f.read_bytes() if f.is_file() else None for f in files]


def saved(ed, path=PATH):
    return load_show(ed.live.shows_dir / f"{track_slug(path)}.json").items


@pytest.fixture
def full(monkeypatch):
    """A disk that refuses to take a finished file; `full.on` switches it."""
    real = os.replace

    class Disk:
        on, only = False, ""

    def replace(a, b, **more):
        if Disk.on and Disk.only in str(b):
            raise PermissionError(13, "zajęty", str(b))
        return real(a, b, **more)
    monkeypatch.setattr(os, "replace", replace)
    return Disk


# ---- a file that cannot be read for a moment is not a missing file
@pytest.mark.parametrize("which", [0, 1])
def test_a_file_that_cannot_be_read_is_not_taken_for_a_missing_one(ed, monkeypatch, which):
    record(ed, "a", 33, 37, "Rec 2")
    ed.set_sections(PATH, [Section("intro", 1, 33), Section("drop", 33, 107)])
    ed.keep(PATH)
    before, file, real = on_disk(ed), ed._files(PATH)[which], type(ed._files(PATH)[0]).read_text
    busy = [True]

    def read(self, *a, **k):
        if busy[0] and self == file:
            raise PermissionError(13, "zajęty", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(type(file), "read_text", read)
    with pytest.raises(EditorError, match="odczyta"):
        ed.set_lanes(PATH, {"Rec 2": {"mute": True}})
    busy[0] = False
    assert on_disk(ed) == before and not ed.state(PATH)["changed"]
    ed.set_lanes(PATH, {"Rec 2": {"mute": True}})
    ed.discard(PATH)
    assert on_disk(ed) == before


def test_a_note_that_cannot_be_read_is_not_written_over(ed, monkeypatch):
    record(ed, "a", 33, 37, "Rec 2"); ed.keep(PATH)
    before = on_disk(ed)
    record(ed, "s", 41, 45, "Rec 2")                                     # the note: how it was with one block
    note, real, busy = ed._note(PATH), type(ed._note(PATH)).read_text, [True]

    def read(self, *a, **k):
        if busy[0] and self == note:
            raise PermissionError(13, "zajęty", str(self))
        return real(self, *a, **k)
    monkeypatch.setattr(type(note), "read_text", read)
    with pytest.raises(EditorError):
        ed.set_lanes(PATH, {"Rec 2": {"mute": True}})
    ed.changes(); ed.state(PATH)                                          # the page still opens
    busy[0] = False
    ed.discard(PATH)
    assert on_disk(ed) == before


# ---- a file that cannot be written: the program and the disk say the same
def test_a_change_that_cannot_be_saved_does_not_stay_in_the_program_alone(ed, full):
    n = record(ed, "a", 33, 37, "Rec 2")
    ed.set_item(PATH, n, gain=0.5); ed.undo(PATH)
    before, was = on_disk(ed), mine(ed)
    full.on = True
    for change in (lambda: ed.add_fade(PATH, 41, 45), lambda: ed.delete_item(PATH, n), lambda: ed.move_item(PATH, n, 50, 54),
                   lambda: ed.press(PATH, "s", 60, True, "Rec 2"), lambda: ed.set_style(PATH, "techno"), lambda: ed.undo(PATH),
                   lambda: ed.redo(PATH), lambda: ed.set_sections(PATH, [Section("drop", 1, 107)])):
        with pytest.raises(EditorError, match="zapisa"):
            change()
        assert mine(ed) == was and on_disk(ed) == before and not ed.open
    full.on = False
    assert ed.state(PATH)["can_redo"]                                     # no step was used up
    ed.redo(PATH)
    assert ed.state(PATH)["items"][n]["gain"] == 0.5
    ed.undo(PATH); ed.undo(PATH)
    assert mine(ed) == []


def test_the_end_of_a_recording_that_cannot_be_saved_waits_for_the_next_change(ed, full):
    ed.press(PATH, "a", 33, True, "Rec 2")
    full.on = True
    with pytest.raises(EditorError, match="zapisa"):
        ed.stop(PATH, 37)
    full.on = False
    assert mine(ed)[0][2:] == (33, 37)                                    # what they played stays
    record(ed, "s", 41, 45, "Rec 2")
    assert [(i.start_bar, i.end_bar) for i in saved(ed) if i.layer == "reczne"] == [(33, 37), (41, 45)]


def test_sections_that_cannot_be_saved_leave_the_show_too(ed, full):
    record(ed, "a", 33, 37, "Rec 2")
    before, was = on_disk(ed), ed.state(PATH)["sections"]
    full.on, full.only = True, ".sections.json"
    with pytest.raises(EditorError, match="zapisa"):
        ed.set_sections(PATH, [Section("drop", 1, 107)])
    assert on_disk(ed) == before and ed.state(PATH)["sections"] == was


def test_changes_thrown_away_on_a_full_disk_can_be_thrown_away_later(ed, full):
    record(ed, "a", 33, 37, "Rec 2"); ed.keep(PATH)
    before = on_disk(ed)
    record(ed, "s", 41, 45, "Rec 2")
    full.on = True
    with pytest.raises(EditorError, match="zapisa"):
        ed.discard(PATH)
    full.on = False
    assert len(mine(ed)) == 2 and ed.state(PATH)["changed"]
    ed.discard(PATH)
    assert on_disk(ed) == before and len(mine(ed)) == 1


def test_a_show_somebody_is_reading_can_be_saved(tmp_path, ed):
    record(ed, "a", 33, 37, "Rec 2")                                      # an agent reads the file while they edits
    with open(ed.live.shows_dir / f"{track_slug(PATH)}.json", "rb") as reader:
        threading.Timer(0.03, reader.close).start()
        record(ed, "s", 41, 45, "Rec 2")
    assert len([i for i in saved(ed) if i.layer == "reczne"]) == 2


def test_a_wrong_number_is_no_step(ed):
    record(ed, "a", 33, 37, "Rec 2"); ed.undo(PATH)
    with pytest.raises(EditorError):
        ed.delete_item(PATH, 9999)
    assert ed.state(PATH)["can_redo"] and not ed.state(PATH)["can_undo"]


# ---- blocks of an agent they corrected
def proposed(ed, *items, **more):
    done = ed.live.library().propose(PATH, "x", items=[{"effect": e, "start_bar": a, "end_bar": b, "params": p} for e, a, b, p in items], **more)
    assert done["ok"], done
    return done


def accepted(ed):
    ed.live.library().accept(PATH)
    ed.live.forget_track(PATH)


FADE, HIT, PALETTE = ("fade", 33, 41, {"from": 0.5, "to": 0.3}), ("hit", 50, 50.5, {"fixtures": ["cobs"]}), ("palette", 60, 64, {"palette": "Ice Blue"})


@pytest.mark.parametrize("item, correct", [
    (FADE, lambda ed, n: ed.set_fade(PATH, n, level_to=0.9)), (HIT, lambda ed, n: ed.move_item(PATH, n, 51, 51.5)),
    (HIT, lambda ed, n: ed.move_items(PATH, [n], 2)), (HIT, lambda ed, n: ed.set_length(PATH, [n], 0.25)),
    (PALETTE, lambda ed, n: ed.set_item(PATH, n, gain=0.4)), (PALETTE, lambda ed, n: ed.trim_items(PATH, [n], 62, "end")),
    (PALETTE, lambda ed, n: ed.split_items(PATH, [n], 62)), (("uv", 70, 72, {}), lambda ed, n: ed.set_fx(PATH, n, 0.3)),
    (("home", 80, 84, {"look": "wave"}), lambda ed, n: ed.set_home(PATH, n, {"level": 0.2}))])
def test_a_block_of_an_agent_he_corrected_is_his(ed, item, correct):
    proposed(ed, item, ("hit", 90, 90.5, {"fixtures": ["cobs"]}))
    accepted(ed)
    correct(ed, next(n for n, i in enumerate(ed.show(PATH).items) if by_agent(i) and i.effect == item[0]))
    their = [copy.deepcopy(i) for i in saved(ed) if i.layer == "reczne" and i.effect == item[0] and i.start_bar < 90]
    assert their and not any(by_agent(i) for i in their)
    proposed(ed)                                                          # "take all of mine away"
    accepted(ed)
    assert [i for i in saved(ed) if i.layer == "reczne"] == their           # their stays as they left it, the untouched one went


# ---- sections and styles
def test_sections_in_any_order_keep_his_styles(ed):
    ed.put_style(PATH, "disco", 9, 15)
    parts = [{"kind": "intro", "start_bar": 1, "end_bar": 33}, {"kind": "drop", "start_bar": 33, "end_bar": 107}]
    for given in (parts, parts[::-1]):
        assert ed.live.library().propose(PATH, "x", sections=given)["ok"]
        track = ed.live.library().proposal_show(PATH).track
        assert [s["start_bar"] for s in track["sections"]] == [1, 33]
        assert track["style_blocks"] == [{"style": "disco", "start_bar": 9, "end_bar": 15}]
    ed.set_sections(PATH, [Section("drop", 33, 107), Section("intro", 1, 33)])
    assert ed.state(PATH)["style_blocks"] and [s["start_bar"] for s in ed.state(PATH)["sections"]] == [1, 33]
    assert [s.start_bar for s in load_sections(ed.live.analysis_dir, PATH, None)] == [1, 33]


def test_undo_takes_his_sections_back_with_the_show(ed):
    ed.set_sections(PATH, [Section("intro", 1, 33), Section("drop", 33, 107)])
    before = on_disk(ed)
    ed.set_sections(PATH, [Section("intro", 1, 49), Section("drop", 49, 107)])
    after = on_disk(ed)
    ed.undo(PATH)
    assert on_disk(ed) == before
    ed.redo(PATH)
    assert on_disk(ed) == after


# ---- fragments
def test_an_import_never_changes_a_fragment_that_is_in_use(ed, tmp_path, monkeypatch):
    monkeypatch.setattr(ss_import, "song_id", lambda path: "X")
    source, lib = tmp_path / "{X}.ssfile", ed.live.library()
    source.write_bytes(SHOW)
    assert ss_import.import_show(lib, PATH, tmp_path)["ok"]
    accepted(ed)
    n = next(n for n, i in enumerate(ed.show(PATH).items) if i.effect == "fragment")
    ed.copy_items(PATH, [n]); ed.paste_items(OTHER, 1)
    kept = {f: f.read_bytes() for f in fragments.FOLDER.iterdir()}
    shows, lit = on_disk(ed, OTHER), light(ed, 4.5, path=OTHER)
    lib._saved(PATH).unlink(); ed.live.forget_track(PATH)                 # the first track's show is gone, and it is imported again
    changed = ss_import.parse(SHOW)
    changed["all"]["level"] = [(0, 0.1), (20000, 0.1)]
    changed["lamps"][12]["own"] = []
    monkeypatch.setattr(ss_import, "parse", lambda data: copy.deepcopy(changed))
    assert ss_import.import_show(lib, PATH, tmp_path)["ok"]
    assert {f: f.read_bytes() for f in kept} == kept and on_disk(ed, OTHER) == shows and light(ed, 4.5, path=OTHER) == lit
    new = next(i for i in lib.proposal_show(PATH).items if i.effect == "fragment").params["fragment"]
    assert fragments.load(new)["lamps"]["par_rgb_d"]["level"][0][1] == 0.1
    lib.reject(PATH)
    assert light(ed, 4.5, path=OTHER) == lit
    count = len(list(fragments.FOLDER.iterdir()))
    ss_import.import_show(lib, PATH, tmp_path)                            # the same again: no third file
    assert len(list(fragments.FOLDER.iterdir())) == count == 2


def test_the_style_is_learned_from_the_import_the_show_plays(ed, tmp_path, monkeypatch, capsys):
    from lightshow import mystyle
    monkeypatch.setattr(ss_import, "song_id", lambda path: "X")
    (tmp_path / "{X}.ssfile").write_bytes(SHOW)
    lib = ed.live.library()
    fragments.FOLDER.mkdir(parents=True)
    (fragments.FOLDER / f"{track_slug(PATH)}.json").write_text('{"name": "x", "bars": 1, "lamps": {}}', encoding="utf-8")     # an older import
    assert ss_import.import_show(lib, PATH, tmp_path)["ok"]
    lib.accept(PATH)
    played = next(i for i in lib.current_show(PATH).items if i.effect == "fragment").params["fragment"]
    monkeypatch.setattr("lightshow.agent.open_library", lambda: lib)
    monkeypatch.setattr("sys.stdout", type("Out", (), {"reconfigure": lambda *a, **k: None, "write": lambda *a: 0, "flush": lambda *a: None})())
    mystyle.main()
    assert played != track_slug(PATH) and fragments.load("moj-styl-1")["from"] == [played]


# ---- deciding about a proposal
@pytest.fixture
def page(ed):
    """The program as today's page talks to it."""
    live = ed.live
    live._editor, live.follower, live.source = ed, Follower(live.show.track["path"]), "vdj"
    server = make_live_server(live, host="127.0.0.1", port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/editor/"

    def ask(action, **body):
        data = None if action.startswith("state") else json.dumps(body | {"path": PATH}).encode()
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(base + action, data=data, headers={"Content-Type": "application/json"})).read())
        except urllib.error.HTTPError as error:
            return json.loads(error.read())
    from urllib.parse import quote
    ask.state = lambda: ask("state?path=" + quote(PATH))
    yield ask
    live.stop()
    server.shutdown()


def test_the_proposal_he_saw_is_the_one_he_accepts(ed, page):
    record(ed, "a", 5, 9, "Rec 2")
    before = on_disk(ed)
    proposed(ed, ("fade", 33, 41, {"from": 0.2, "to": 0.2}))
    seen = page.state()["proposal"]
    proposed(ed, ("fade", 33, 41, {"from": 0.9, "to": 0.9}))              # the agent changes its mind
    answer = page("proposal/accept")
    assert not answer["ok"] and "nowsz" in answer["error"] and on_disk(ed) == before
    assert page.state()["can_undo"] and not page.state()["can_redo"] and page.state()["proposal"]["version"] != seen["version"]
    assert page("proposal/accept")["ok"]                                  # now they have seen it
    assert [i.params["from"] for i in saved(ed) if i.effect == "fade"] == [0.9]


def test_a_program_that_names_the_version_needs_no_page(ed, page):
    proposed(ed, FADE)
    page.state()
    proposed(ed, HIT)
    old = page("proposal/accept", version="stara")
    assert not old["ok"] and page("proposal/accept", version=ed.live.library().proposal(PATH)["version"])["ok"]


def test_a_rejected_proposal_is_no_step(ed, page):
    record(ed, "a", 33, 37, "Rec 2"); ed.undo(PATH)
    before = on_disk(ed)
    proposed(ed, FADE)
    assert page("proposal/reject")["ok"]
    assert page.state()["can_redo"] and not page.state()["can_undo"] and on_disk(ed) == before
    assert not page("proposal/reject")["ok"] and page.state()["can_redo"]


def test_an_old_proposal_that_breaks_the_rules_is_not_accepted(ed):
    record(ed, "a", 5, 9, "Rec 2")
    before, lib = on_disk(ed), ed.live.library()
    proposed(ed, FADE)
    show = lib.proposal_show(PATH)
    show.items.append(Item("reczne", "hit", 60, 61, {"fixtures": ["fog"], "lane": "Agent"}))
    save_show(show, lib._proposal(PATH))
    ed.live.proposal_preview = PATH
    assert not any("fog" in i.params.get("fixtures", []) for i in ed.live._track_show(PATH).items)      # nor shown
    with pytest.raises(ValueError, match="dym"):
        lib.accept(PATH)
    assert on_disk(ed) == before


def test_a_full_disk_answers_the_page(ed, page, full):
    record(ed, "a", 5, 9, "Rec 2")
    proposed(ed, FADE)
    before = on_disk(ed)
    full.on = True
    for action, body in (("proposal/accept", {}), ("lanes", {"auto_mute": True}), ("undo", {})):
        answer = page(action, **body)
        assert not answer["ok"] and "zapisa" in answer["error"]
        assert on_disk(ed) == before
    full.on = False
    assert page("proposal/accept")["ok"]


# ---- the show the program starts with
def test_the_main_show_as_he_saved_it_is_the_one_that_opens(ed):
    live = ed.live
    path = live.show.track["path"]
    live.follower = Follower(path)
    first = copy.deepcopy(live.show)
    record(ed, "a", 33, 37, "Rec 2", path=path)
    their = on_disk(ed, path)
    live.show, live._editor = copy.deepcopy(first), None                  # the program is started again
    live.own_show()
    again = live.editor()
    assert mine(again, path) and live.show.items == saved(ed, path)
    again.keep(path); record(again, "s", 41, 45, "Rec 2", path=path)
    again.discard(path)
    assert on_disk(ed, path) == their and len(mine(again, path)) == 1


def test_an_accepted_proposal_for_the_main_show_plays_at_once(ed):
    live = ed.live
    path = live.show.track["path"]
    live.follower = Follower(path)
    live.tracks[path.lower()] = copy.copy(live.tracks[PATH.lower()])
    live.tracks[path.lower()].path = path
    assert live.library().propose(path, "x", items=[{"effect": "uv", "start_bar": 9, "end_bar": 10, "params": {}}])["ok"]
    ed.accept(path); live.forget_track(path)
    assert live.show.items == saved(ed, path) and live.show.items[-1].effect == "uv"
    ed.undo(path)
    assert live.show.items == saved(ed, path) and live.show.items[-1].effect != "uv"


# ---- a preview at the lamps
def test_a_preview_keeps_the_rules_of_the_lamps(ed):
    """They may look at a proposal at the lamps; what adds up in it to a strobe or long smoke is still stopped."""
    live, lib = ed.live, ed.live.library()
    live.follower = Follower(live.show.track["path"])
    live.follower.path = PATH
    lamps = [*(f"par_rgb_{k}" for k in "abcd"), "par_rgbwauv_1", "par_rgbwauv_2", "cob_1", "cob_2"]
    show = lib.current_show(PATH)
    show.items = [Item("reczne", "hit", 1 + n / 16, 1 + n / 16 + 1 / 32, {"fixtures": lamps, "level": 1.0, "by": "agent"}) for n in range(160)]
    show.items += [Item("reczne", "fog", 1, 3, {"level": 1.0}), Item("reczne", "hit", 1, 9, {"fixtures": ["fog", "laser_green"]})]
    assert lib.save_proposal(PATH, show, "x")["ok"] is False               # not even taken
    save_show(show, lib._proposal(PATH))                                  # so: written by hand
    live.proposal_preview = PATH
    channel, spb, frames = live.rig.address("cob_1", "intensity") - 1, show.grid.seconds_per_bar, []
    live.transport.set(0.0, True, 0.0)
    for n in range(12 * 40):
        if n % 20 == 0:
            live.transport.set(n / 40, True, n / 40)
        frames.append(live.frames(n / 40)[1])
    lit = [f[channel] > 100 for f in frames]
    flashes = lambda part: sum(b and not a for a, b in zip(part, part[1:]))
    assert flashes(lit[:60]) > 3                                          # it is the proposal that plays
    assert flashes([f[channel] > 200 for f in frames[int(3.6 * 40):]]) <= 2       # and the flashing melts
    assert sum(f[190] > 0 for f in frames) <= 2 * spb * 40 + 4               # smoke: its own block, no more
