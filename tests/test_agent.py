"""The agent's command line: whole playlists at once, only proposals, nothing of the owner's overwritten."""
import json

import pytest

from lightshow.agent import Agent, main
from lightshow.analysis import track_slug
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.proposals import Library
from lightshow.rig import Rig
from lightshow.show import Item, load_show, save_show
from lightshow.vdj_db import Track

A, B = r"H:\Merkury - Test (Extended Mix).mp3", r"H:\Piëtro - Żółty.mp3"
GRID = Grid(bpm=128.0, first_beat=0.0)


@pytest.fixture
def agent(tmp_path):
    tracks = {p.lower(): Track(GRID, GRID.seconds_at(107), [(GRID.seconds_at(49), GRID.seconds_at(65))], p) for p in (A, B)}
    lib = Library(tracks, tmp_path / "shows", tmp_path / "analysis", Rig.load(), autoloop_bank())
    lists = tmp_path / "vdj" / "Playlists"
    lists.mkdir(parents=True)
    (lists / "Impreza.m3u").write_text(f"{B}\n{A}\nI:\\Nie ma - Go.mp3\n{A}\n", encoding="utf-8")
    return Agent(lib, tmp_path / "vdj", rows=[{"path": A, "genre": "Techno"}])


def own(agent, path, *items):
    show = agent.lib.current_show(path)
    show.items += items
    save_show(show, agent.lib._saved(path))


def test_a_playlist_in_its_order_with_what_cannot_be_done(agent):
    assert agent.lists() == [{"list": "Impreza", "tracks": 3, "ready": 2, "without_grid": 1}]
    found = agent.find(playlist="Impreza")
    assert [t["path"] for t in found["tracks"]] == [B, A] and found["without_grid"] == [r"I:\Nie ma - Go.mp3"]
    assert found["tracks"][1]["id"] == track_slug(A) and found["tracks"][1]["status"] == "wygenerowany"
    assert [t["path"] for t in agent.find(query="pietro zolty")["tracks"]] == [B]          # accents do not matter


def test_describe_says_what_plays_and_how_bright_it_is(agent):
    d = agent.describe(track_slug(A))
    assert d["genre"] == "Techno" and d["bpm"] == 128 and d["sections_from"] == "vdj"
    parts = {s["kind"]: s for s in d["sections"]}
    assert parts["break"]["start_bar"] == 49 and parts["break"]["loops"]
    assert parts["drop"]["pars"] > parts["break"]["pars"] > 0
    assert any("dźwięk" in w for w in d["warnings"])                                    # not read yet


def test_music_that_disagrees_with_the_parts_is_pointed_out(agent, monkeypatch):
    low = [0.9] * 32 + [0.1] * 16 + [0.9] * 58                                          # quiet at 33-48, the break says 49-64
    monkeypatch.setattr("lightshow.agent.load_energy", lambda folder, track: {"step": 1.0, "low": low, "rms": low})
    text = " ".join(agent.describe(A)["warnings"])
    assert "takcie 33" in text and "przerwa 49" in text


def test_a_plan_for_many_tracks_at_once(agent):
    done = agent.propose([
        {"track": track_slug(A), "note": "ciemniej", "style": "techno", "loops": [{"start_bar": 49, "loop": "Deep Red Calm"}],
         "items": [{"effect": "fade", "start_bar": 57, "end_bar": 65, "params": {"from": 1, "to": 0.1}}]},
        {"track": B, "note": "zły", "loops": [{"start_bar": 49, "loop": "Nie ma takiego"}]},
        {"track": "nieznany", "note": "x"}])
    assert [r["ok"] for r in done] == [True, False, False] and "Nie ma takiego" in done[1]["errors"][0]
    show = agent.lib.proposal_show(A)
    assert [i.params["loop"]["name"] for i in show.items if i.effect == "autoloop" and i.start_bar == 49] == ["Deep Red Calm"]
    dim = next(i for i in show.items if i.effect == "fade")
    assert dim.params["lane"] == "Jasność" and dim.params["groups"] == ["heads", "pars", "cob"]
    assert not agent.lib._saved(A).is_file() and [p["note"] for p in agent.pending()] == ["ciemniej"]
    after = {s["kind"]: s for s in agent.describe(A, proposal=True)["sections"]}
    assert after["break"]["loops"] == ["Deep Red Calm"]


def test_a_new_proposal_replaces_what_the_agent_added_before(agent):
    flash = {"effect": "hit", "start_bar": 65, "end_bar": 65.25, "params": {"fixtures": ["cob_1"]}}
    for _ in range(2):
        assert agent.propose([{"track": A, "note": "x", "items": [flash]}])[0]["ok"]
        agent.accept([A])
    assert sum(i.params.get("by") == "agent" for i in load_show(agent.lib._saved(A)).items) == 1


def test_the_owners_blocks_are_left_alone(agent):
    mine = Item("reczne", "palette", 33, 49, {**{}, "lane": "Rec 2", "only": ["color"], "par_colors": ["#ff0000"] * 6,
                                              "head_colors": ["#ff0000"] * 4, "par_level": 1, "head_level": 1})
    own(agent, A, mine)
    flash = lambda bar: {"effect": "hit", "start_bar": bar, "end_bar": bar + 0.25, "params": {"fixtures": ["cob_1"]}}
    refused = agent.propose([{"track": A, "note": "x", "items": [flash(40)]}])[0]
    assert not refused["ok"] and "nagran" in refused["errors"][0]
    assert agent.propose([{"track": A, "note": "x", "style": "techno", "items": [flash(65)]}])[0]["ok"]
    assert any(i.params.get("lane") == "Rec 2" and i.start_bar == 33 for i in agent.lib.proposal_show(A).items)
    assert agent.find(query="merkury")["tracks"][0]["status"] == "nagrany"


def test_accept_keeps_a_copy_and_reject_changes_nothing(agent):
    own(agent, A)
    before = agent.lib._saved(A).read_bytes()
    agent.propose([{"track": A, "note": "x", "style": "techno"}, {"track": B, "note": "y", "style": "disco"}])
    assert agent.reject([B])[0]["ok"] and not agent.lib._saved(B).is_file()
    assert agent.accept([A])[0]["ok"] and load_show(agent.lib._saved(A)).track["style"] == "techno"
    assert (agent.lib.shows_dir / f"{track_slug(A)}.bak.json").read_bytes() == before
    assert not agent.accept([A])[0]["ok"]                                               # nothing pending any more


def test_the_command_line_speaks_json(agent, tmp_path, capsys):
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([{"track": B, "note": "żółto", "style": "disco"}], ensure_ascii=False), encoding="utf-8")
    assert main(["propose", str(plan)], agent) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["describe", "--list", "Impreza"], agent) == 0
    assert [json.loads(line)["name"] for line in capsys.readouterr().out.splitlines()][:2] == ["Piëtro - Żółty", "Merkury - Test (Extended Mix)"]
    assert main(["accept", "--list", "Impreza"], agent) == 0 and agent.pending() == []
    assert main(["describe", "nie-ma"], agent) == 1


# ---------------------------------------------------------------- parts worked out from the bass
def bass(*runs):
    """(how strong, how many bars) -> the bass bar by bar."""
    return [level for level, bars in runs for _ in range(bars)]


def parts(low):
    from lightshow.audio import sections_from_bass
    found = sections_from_bass(low)
    return found and [(s.kind, s.start_bar, s.end_bar) for s in found]


def test_the_drop_is_where_the_bass_comes_back():
    low = bass((0.1, 16), (0.9, 24), (0.1, 8), (0.9, 24), (0.1, 26), (0.9, 38), (0.0, 7))
    assert parts(low) == [("intro", 1, 17), ("groove", 17, 41), ("break", 41, 45), ("build", 45, 49), ("drop", 49, 65), ("groove", 65, 73),
                          ("break", 73, 91), ("build", 91, 99), ("drop", 99, 115), ("groove", 115, 137), ("outro", 137, 144)]


def test_a_bar_without_the_kick_is_no_break_and_a_loud_start_has_an_intro_too():
    low = bass((0.9, 30), (0.2, 2), (0.9, 8), (0.1, 16), (0.9, 40))
    assert parts(low) == [("intro", 1, 17), ("groove", 17, 41), ("break", 41, 49), ("build", 49, 57), ("drop", 57, 73),
                          ("groove", 73, 81), ("outro", 81, 97)]


def test_a_kick_that_comes_in_during_a_bar_starts_the_part_at_the_next_one():
    low = bass((0.1, 16), (0.9, 16), (0.1, 15), (0.6, 1), (0.9, 40), (0.1, 18))
    assert [a for kind, a, _ in parts(low) if kind == "drop"] == [49]


def test_half_the_bass_coming_back_is_not_the_drop_yet():
    low = bass((0.1, 16), (0.9, 16), (0.1, 16), (0.5, 8), (0.9, 40), (0.1, 16), (0.5, 16), (0.1, 8), (0.9, 24), (0.1, 16))
    kinds = parts(low)
    assert [a for kind, a, _ in kinds if kind == "drop"] == [57, 137] and ("build", 49, 57) in kinds
    assert ("groove", 113, 129) in kinds                                # half the bass and quiet again: no drop there


def test_a_rise_and_a_stop_right_before_the_drop_belong_to_the_build():
    low = bass((0.1, 16), (0.9, 16), (0.1, 14), (0.5, 2), (0.05, 1), (0.9, 40), (0.1, 16))
    assert ("build", 39, 50) in parts(low) and [a for kind, a, _ in parts(low) if kind == "drop"] == [50]


def test_flat_bass_gives_no_parts():
    assert parts(bass((0.9, 100))) is None and parts(bass((0.1, 3))) is None and parts([]) is None


def listen(monkeypatch, low):
    from lightshow.audio import sections_from_bass
    energy = {"step": 1.0, "low": low, "rms": low}
    monkeypatch.setattr("lightshow.agent.load_energy", lambda folder, track: energy)
    return sections_from_bass(low)


LOW = bass((0.1, 16), (0.9, 16), (0.1, 16), (0.9, 40), (0.1, 18))


def test_a_plan_can_take_the_parts_from_the_bass(agent, monkeypatch):
    listen(monkeypatch, LOW)
    d = agent.describe(A)
    assert ["drop", 49, 65] in d["parts_from_bass"]
    given = [[k, a, b] for k, a, b in d["parts_from_bass"] if k != "drop"] + [["drop", 49, 57], ["groove", 57, 65]]
    assert agent.propose([{"track": A, "note": "x", "sections": given}])[0]["ok"]      # what describe says can be edited and sent
    assert len(agent.describe(A, bars=True)["bass_per_bar"]) == len(LOW)
    assert agent.propose([{"track": A, "note": "x", "sections": "bass"}])[0]["ok"]
    assert [s["start_bar"] for s in agent.lib.proposal_show(A).track["sections"] if s["kind"] == "drop"] == [49]
    listen(monkeypatch, [0.9] * 106)
    assert "nie słychać" in agent.propose([{"track": A, "note": "x", "sections": "bass"}])[0]["errors"][0]


def test_parts_the_owner_set_himself_stay(agent, monkeypatch):
    from lightshow.analysis import Section, save_manual
    listen(monkeypatch, LOW)
    save_manual(agent.lib.analysis_dir, A, [Section("intro", 1, 17), Section("drop", 17, 107)])
    assert agent.describe(A)["sections_from"] == "manual"
    assert "właściciel" in agent.propose([{"track": A, "note": "x", "sections": "bass"}])[0]["errors"][0]
    assert "sections" not in agent.draft([A], "techno")[0][0]


def test_a_draft_for_a_playlist_is_ready_to_propose(agent, monkeypatch, tmp_path, capsys):
    listen(monkeypatch, LOW)
    own(agent, B, Item("reczne", "hit", 40, 41, {"fixtures": ["cob_1"], "lane": "Rec 3"}))
    plans, look = agent.draft([A, B], "techno")
    assert [p["track"] for p in plans] == [track_slug(A)]                                # the recorded one is left alone
    assert plans[0]["sections"] == "bass" and plans[0]["style"] == "techno" and "49" in plans[0]["note"]
    assert look[1]["skipped"] and "nagran" in look[1]["skipped"]
    assert agent.propose(plans)[0]["ok"]
    target = tmp_path / "plan.json"
    assert main(["draft", "--list", "Impreza", "--style", "disco", "-o", str(target)], agent) == 0
    assert json.loads(target.read_text(encoding="utf-8"))[0]["style"] == "disco" and len(capsys.readouterr().out.splitlines()) == 2


def test_music_long_before_the_first_bar_is_pointed_out(agent):
    late = Track(Grid(bpm=128.0, first_beat=31.0), 200.0, [], A)
    agent.lib.tracks[A.lower()] = late
    assert agent.describe(A)["lead_in_s"] == 31 and agent.draft([A])[1][0]["lead_in_s"] == 31
    assert not any("ciemno" in w for w in agent.describe(A)["warnings"])               # no plan can change it


def test_silence_at_the_end_of_the_file_is_pointed_out(agent, monkeypatch):
    listen(monkeypatch, bass((0.1, 16), (0.9, 16), (0.1, 16), (0.9, 24), (0.0, 34)))
    assert any("cisza od taktu 73" in w for w in agent.describe(A)["warnings"])


def test_the_draft_looks_at_its_own_parts(agent, monkeypatch):
    listen(monkeypatch, bass((0.1, 16), (0.9, 16), (0.1, 16), (0.9, 40), (0.1, 3), (0.9, 5), (0.1, 10)))
    assert agent.draft([A])[1][0]["look_at"] == []                      # a short stop is nothing to correct


def test_vocabulary_answers(agent, capsys):
    assert main(["vocabulary"], agent) == 0
    words = json.loads(capsys.readouterr().out)
    assert "drop" in words["section_kinds"] and "Violet Haze" in [l["name"] for l in words["loops"]["smooth"]] and "fade" in words["effects"]


def test_a_proposal_is_measured_when_asked(agent, tmp_path, capsys):
    file = tmp_path / "plan.json"
    file.write_text(json.dumps([{"track": A, "note": "x"}]), encoding="utf-8")
    assert main(["propose", str(file), "--check"], agent) == 0
    got = json.loads(capsys.readouterr().out)
    assert {"brightness_per_4_bars", "drops", "warnings"} <= got["check"].keys()
