"""What a connected model gets: a guide, true facts about the music, a check of its own show, and closed doors."""
import json

import pytest

from lightshow.agent import Agent
from lightshow.analysis import Section, save_manual
from lightshow.autoloops_bank import autoloop_bank
from lightshow.grid import Grid
from lightshow.mcp_server import handle
from lightshow.proposals import Library
from lightshow.rig import Rig
from lightshow.show import Item, Show, validate
from lightshow.vdj_db import Track

PATH = r"H:\Kometa - ZABAWA (Extended Mix).mp3"
GRID = Grid(bpm=150.0, first_beat=0.0)


@pytest.fixture
def lib(tmp_path):
    rig = Rig.load()
    tracks = {PATH.lower(): Track(GRID, GRID.seconds_at(100), [(GRID.seconds_at(33), GRID.seconds_at(65))], PATH)}
    return Library(tracks, tmp_path / "shows", tmp_path / "analysis", rig, autoloop_bank())


@pytest.fixture
def ask(lib, monkeypatch):
    monkeypatch.setattr("lightshow.mcp_server.compute_energy", lambda *a: None)     # there is no file to listen to
    monkeypatch.setattr("lightshow.mcp_server.compute_heard", lambda *a: None)

    def call(tool, **args):
        out = handle(lib, {"id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}})["result"]
        text = out["content"][0]["text"]
        return ("ERROR " + text) if out.get("isError") else json.loads(text)
    return call


def item(effect, a, b, **params):
    return {"effect": effect, "start_bar": a, "end_bar": b, "params": params}


# ---- closed doors
@pytest.mark.parametrize("effect", ["hit", "strobe"])
@pytest.mark.parametrize("lamp", ["fog", "laser_green", "laser_rgb"])
def test_no_effect_is_a_way_round_to_smoke_or_lasers(ask, lib, effect, lamp):
    got = ask("propose_show", path=PATH, note="x", items=[item(effect, 10, 10.5, fixtures=[lamp])])
    assert not got["ok"] and lamp in got["errors"][0]
    sneaky = Show({"path": PATH}, GRID, [Item("reczne", effect, 10, 10.5, {"fixtures": [lamp]})])
    assert validate(sneaky, lib.rig)                                           # nor in any saved show


def test_many_quick_hits_are_a_strobe(ask):
    hits = [item("hit", 60 + n / 16, 60 + n / 16 + 1 / 32, fixtures=["pars", "heads", "cobs"]) for n in range(48)]
    got = ask("propose_show", path=PATH, note="x", items=hits)
    assert not got["ok"] and "strobe" in got["errors"][0]
    assert ask("propose_show", path=PATH, note="x", items=[item("hit", 60 + n, 60.25 + n, fixtures=["cobs"]) for n in range(8)])["ok"]


def test_the_owners_own_sections_stay(ask, lib):
    save_manual(lib.analysis_dir, PATH, [Section("intro", 1, 33), Section("drop", 33, 100)])
    got = ask("propose_show", path=PATH, note="x", sections=[{"kind": "drop", "start_bar": 1, "end_bar": 100}])
    assert not got["ok"] and "właściciel" in got["errors"][0]


def test_a_preview_is_refused_while_the_real_lamps_are_on(ask, monkeypatch):
    sent = []
    monkeypatch.setattr("lightshow.mcp_server._lamps_on", lambda: True)
    monkeypatch.setattr("lightshow.mcp_server._live", lambda *a: sent.append(a) or {"ok": True})
    assert ask("preview_proposal", path=PATH)["ok"] is False and not sent
    assert ask("preview_proposal", path=PATH, on=False)["ok"]                    # switching off is always fine


# ---- what it is told
def test_the_guide_reaches_every_model(lib, ask):
    told = handle(lib, {"id": 1, "method": "initialize"})["result"]["instructions"]
    assert told == ask("guide")["guide"] and 200 < len(told.split()) < 800
    for word in ("describe_track", "bass", "drop", "check", "laser", "ceiling", "note"):
        assert word in told.lower()


def test_a_track_is_found_by_words_in_any_order(ask):
    got = ask("list_tracks", query="extended zabawa kometa")
    assert got["total"] == 1 and got["tracks"][0]["path"] == PATH


def test_a_track_is_described_with_what_the_program_knows(ask):
    got = ask("describe_track", path=PATH)
    assert {"sections", "sections_from", "warnings", "owner_blocks", "style", "automatic_strobes"} <= got.keys()
    part = got["sections"][0]
    assert {"kind", "start_bar", "end_bar", "loops", "loop_starts", "brightness", "colours"} <= part.keys()


def test_the_vocabulary_can_be_used_as_it_is_written(ask):
    words = ask("vocabulary")
    assert all(ask("propose_show", path=PATH, note="x", items=[item(name, 20, 20.25, **about["example"])])["ok"]
               for name, about in words["effects"].items())
    loops = [l for bank in words["loops"].values() for l in bank]
    assert len(loops) == 32 and {"name", "colours", "pars", "heads", "energy"} <= loops[0].keys()
    assert set(words["styles"]) >= {"bigroom", "techno", "disco"} and all(words["styles"].values())


def test_a_palette_is_used_by_name_and_a_move_has_defaults(ask, lib):
    got = ask("propose_show", path=PATH, note="x", items=[item("palette", 20, 24, palette="Ice Blue"), item("move", 24, 28, position="fan")])
    assert got["ok"]
    move = next(i for i in lib.proposal_show(PATH).items if i.effect == "move")
    assert move.params["only"] == ["target"]                                   # the heads keep the show's colours


@pytest.mark.parametrize("bad, word", [
    (item("hit", 20, 20.5, fixtures=["cobs"], colour="#ff0000"), "colour"), (item("hit", 20, 20.5, fixtures=["cobs"], level=5), "level"),
    (item("hit", 20, 20.5, fixtures=["cobs"], color="red"), "#rrggbb"), (item("hit", 900, 901, fixtures=["cobs"]), "900"),
    (item("palette", 20, 22, palette="Nope"), "Ice Blue"), (item("hit", 20, 21), "fixtures"), (item("dance", 20, 21), "hit")])
def test_a_mistake_is_explained(ask, bad, word):
    got = ask("propose_show", path=PATH, note="x", items=[bad])
    assert not got["ok"] and word in got["errors"][0] and "Error(" not in got["errors"][0]


def test_a_gap_between_sections_is_refused(ask):
    got = ask("propose_show", path=PATH, note="x", sections=[{"kind": "intro", "start_bar": 1, "end_bar": 20}, {"kind": "drop", "start_bar": 30, "end_bar": 100}])
    assert not got["ok"] and "20" in got["errors"][0]


# ---- what it learns about its own show
def test_a_proposal_is_measured(ask):
    got = ask("propose_show", path=PATH, note="x", style="bigroom", items=[item("fade", 34, 40, **{"from": 0.5, "to": 0.3})])
    assert got["ok"]
    check = got["check"]
    assert check["drops"] and check["drops"][0]["times_brighter_than_the_quiet_part_before"] > 1
    assert {"sections", "warnings", "loops_repeated"} <= check.keys()
    back = ask("get_proposal", path=PATH)
    assert any(i["effect"] == "fade" for i in back["agent_items"]) and back["sections"][0]["loops"]


def test_a_part_of_the_track_may_have_another_style_and_the_contrast_can_be_set(ask, lib):
    got = ask("propose_show", path=PATH, note="x", contrast=0.9, style="disco", style_blocks=[{"style": "techno", "start_bar": 65, "end_bar": 90}])
    show = lib.proposal_show(PATH)
    assert got["ok"] and show.track["contrast"] == 0.9 and show.track["style_blocks"][0]["style"] == "techno"
    assert not ask("propose_show", path=PATH, note="x", contrast=4)["ok"]


def test_an_unknown_tool_is_called_that(ask):
    assert "nope" in ask("nope") and "propose_show" in ask("nope")


# ---- from the second blind trial
@pytest.mark.parametrize("effect, params", [("fade", {"from": 0, "to": 0}), ("uv", {}), ("palette", {"palette": "Deep Red"}), ("home", {"look": "hit"})])
def test_blinking_made_of_any_effect_is_refused(ask, effect, params):
    got = ask("propose_show", path=PATH, note="x", items=[item(effect, 20 + n / 16, 20 + n / 16 + 1 / 32, **params) for n in range(120)])
    assert not got["ok"] and "strobe" in got["errors"][0]


def test_there_is_a_limit_of_items_and_a_long_hit_is_no_hit(ask):
    assert "120" in ask("propose_show", path=PATH, note="x", items=[item("uv", 1 + n / 4, 1.2 + n / 4) for n in range(130)])["errors"][0]
    assert "hit" in ask("propose_show", path=PATH, note="x", items=[item("hit", 20, 24, fixtures=["cobs"])])["errors"][0]


def test_the_check_shows_how_the_light_goes_and_when_lasers_fire(ask):
    check = ask("propose_show", path=PATH, note="x", style="bigroom")["check"]
    assert len(check["brightness_per_4_bars"]) >= 24 and max(check["brightness_per_4_bars"]) > 3 * min(check["brightness_per_4_bars"])
    assert check["automatic_lasers"] and {"start_bar", "end_bar", "laser"} <= check["automatic_lasers"][0].keys()


def test_a_track_that_is_all_drop_is_warned_about(ask):
    parts = [{"kind": "drop" if n else "intro", "start_bar": 1 + 11 * n, "end_bar": 12 + 11 * n} for n in range(9)]
    assert any("drop" in w and "%" in w for w in ask("propose_show", path=PATH, note="x", sections=parts)["check"]["warnings"])


def test_loops_say_how_bright_they_are(ask):
    loops = {l["name"]: l for bank in ask("vocabulary")["loops"].values() for l in bank}
    assert loops["Full Power"]["brightness"] > loops["Ice Drift"]["brightness"] > 0


# ---- from the third blind trial
def test_the_two_brightness_figures_agree(ask):
    check = ask("propose_show", path=PATH, note="x", style="bigroom")["check"]
    per4 = check["brightness_per_4_bars"]
    for part in check["sections"]:
        a, b = part["start_bar"], part["end_bar"]
        if (a - 1) % 4 == 0 and (b - 1) % 4 == 0:
            mean = sum(per4[(a - 1) // 4:(b - 1) // 4]) / ((b - a) // 4)
            assert abs(mean - part["brightness"]) <= 4, part


def test_a_drop_in_silence_is_pointed_out_and_not_measured(ask, lib, monkeypatch):
    save_manual(lib.analysis_dir, PATH, [Section("intro", 1, 41), Section("drop", 41, 57), Section("outro", 57, 97), Section("drop", 97, 101)])
    loud = {"step": 0.25, "low": [0.8] * 4 * 92 + [0.0] * 4 * 8, "rms": [0.8] * 4 * 92 + [0.0] * 4 * 8}
    for where in ("lightshow.agent.load_energy", "lightshow.mcp_server.load_energy"):
        monkeypatch.setattr(where, lambda *a: loud)
    told = ask("describe_track", path=PATH)
    assert any("97" in w and "cisz" in w for w in told["warnings"]) and "their own sections" in told["sections_note"]
    check = ask("propose_show", path=PATH, note="x")["check"]
    assert [d["start_bar"] for d in check["drops"]] == [41]
    assert ask("get_proposal", path=PATH)["sections_from"] == "manual"


def test_a_loop_split_inside_one_part_is_not_a_repeat(ask):
    check = ask("propose_show", path=PATH, note="x", style="bigroom")["check"]
    for name, times in check["loops_repeated"].items():
        assert times == sum(name in p["loops"] for p in check["sections"]) > 2


def test_the_colours_of_a_film_can_be_given_as_they_are(ask, lib):
    got = ask("propose_show", path=PATH, note="x", items=[item("palette", 40, 48, colors=["#0010ff", "#ff2000"])])
    assert got["ok"], got
    p = next(i for i in lib.proposal_show(PATH).items if i.params.get("by") == "agent").params
    assert p["par_colors"] == ["#0010ff", "#ff2000"] * 3 and p["head_colors"] == ["#0010ff", "#ff2000"] * 2 and p["only"] == ["color"]
    for wrong in ([], ["blue"], ["#0010ff"] * 7, "#0010ff"):
        got = ask("propose_show", path=PATH, note="x", items=[item("palette", 40, 48, colors=wrong)])
        assert not got["ok"] and "#rrggbb" in got["errors"][0]


def test_a_proposal_that_cannot_be_written_is_told_and_the_server_goes_on(lib, monkeypatch):
    from lightshow.mcp_server import answer
    agent = Agent(lib)
    ask = lambda method, **params: json.loads(answer(lib, json.dumps({"id": 7, "method": method, "params": params}), agent))
    lib._proposal(PATH).mkdir(parents=True)                                    # a folder where the file should go
    got = ask("tools/call", name="propose_show", arguments={"path": PATH, "note": "x", "style": "techno"})
    assert got["id"] == 7 and got["result"]["isError"]
    assert ask("ping") == {"jsonrpc": "2.0", "id": 7, "result": {}}
    monkeypatch.setattr("lightshow.mcp_server.call", lambda *a: 1 / 0)          # whatever goes wrong inside
    assert ask("tools/call", name="guide")["result"]["isError"]
    for odd in ("[1]", "7", "{", '{"id": 1, "method": "tools/call", "params": [1]}'):
        assert "error" in json.loads(answer(lib, odd, agent)) or "result" in json.loads(answer(lib, odd, agent))


def test_a_failed_write_keeps_the_last_proposal(ask, lib, monkeypatch):
    import os
    assert ask("propose_show", path=PATH, note="pierwsza", style="techno")["ok"]
    before = lib._proposal(PATH).read_bytes()
    monkeypatch.setattr(os, "replace", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "zajęty")))
    assert "ERROR" in ask("propose_show", path=PATH, note="druga", style="disco")
    assert lib._proposal(PATH).read_bytes() == before


def test_get_proposal_gives_back_every_item(ask):
    items = [item("hit", 57, 57.5, fixtures=["cobs"]), item("fade", 33, 49, **{"from": 0.5, "to": 0.3}), item("uv", 60, 62), item("home", 70, 74, look="wave"),
             item("palette", 80, 84, palette="Ice Blue"), item("move", 85, 89, position="fan"), item("strobe", 20, 20.5, fixtures=["pars"]), item("blackout", 95, 95.5)]
    got = ask("propose_show", path=PATH, note="x", items=items)
    assert got["ok"], got
    back = ask("get_proposal", path=PATH)["agent_items"]
    assert [(i["effect"], i["start_bar"], i["end_bar"]) for i in back] == [(i["effect"], i["start_bar"], i["end_bar"]) for i in items]
    assert ask("propose_show", path=PATH, note="x", items=back)["ok"]          # and they can be sent again as they came


def test_an_agent_cannot_call_its_block_the_owners(ask):
    assert not ask("propose_show", path=PATH, note="x", items=[item("strobe", 20, 20.5, fixtures=["pars"], own=True)])["ok"]
