"""Every lamp the library offers: it is dark when the show is, bright when it is bright, and never blinks by itself."""
import copy
import json
from pathlib import Path

import pytest

from conftest import EXAMPLE
from lightshow import ofl, settings
from lightshow.effects import FixtureState
from lightshow.engine import to_dmx
from lightshow.export import rig_json
from lightshow.rig import Rig, head_direction

BAD = {"Effect", "ColorPreset", "WheelRotation", "WheelShake", "PanContinuous", "TiltContinuous", "Prism", "Maintenance"}


def usable():
    seen = set()
    for name in ofl.names():
        data = ofl.load(name)
        if (mark := data["name"] + str(data["modes"][0])) in seen:
            continue
        seen.add(mark)
        for mode in data["modes"]:
            title = mode.get("shortName") or mode["name"]
            try:
                yield name, title, data, mode, ofl.profile(name, title)
            except ofl.NotThis:
                pass


def room(*lamps, **more):
    return copy.deepcopy(EXAMPLE) | {"lamps": [{"y": 1.0, "x": 1.0 + n} | lamp for n, lamp in enumerate(lamps)], "home": {}, "laser_looks": []} | more


SPARE = {"key": "zapas", "profile": "par_7ch", "address": 500}


def test_no_lamp_of_the_library_blinks_or_runs_a_program_at_any_brightness():
    """What really goes out, looked up in the lamp's own table."""
    kinds, levels = {}, (0.0, 0.004, 0.02, 0.1, 0.3, 0.5, 0.53, 0.75, 0.94, 1.0)
    for name, title, data, mode, made in usable():
        rig = Rig.of(settings.check(room({"key": "x", "fixture": name, "mode": title, "address": 1}, SPARE, allow={"fog": True})))
        kinds[made["kind"]] = kinds.get(made["kind"], 0) + 1
        doc, played = ofl._Doc(data), {made["channels"][c] for c in made["channels"] if c in ("intensity", "dimmer") or c.startswith("cell")}
        table = [(n, channel, *doc.channel(channel, pixel)) for n, (channel, pixel) in enumerate(doc.mode(mode), 1) if channel is not None]
        for level in levels:
            for colour in ((1.0, 0.2, 0.0), (0.0, 0.0, 1.0)):
                out = to_dmx({"x": FixtureState(intensity=level, color=colour, target=(3.0, 2.0, 0.0))}, rig, rig.cal)
                for number, channel, about, finer in table:
                    if finer:
                        continue
                    now = ofl.at(ofl.caps(about), out[number - 1])
                    where = f"{name} [{title}] {channel} = {out[number - 1]}: {now}"
                    if ofl.blinks(now) or now["type"] in BAD:          # only "a strobe at 0 Hz" or "off" may stand there
                        assert ofl._harmless(now), where
                    if number in played:
                        assert out[number - 1] == 0 if level == 0 else now["type"] == "Intensity", where
    assert kinds["head"] > 100 and kinds["par"] > 200 and sum(kinds.values()) > 1400


def test_lasers_never_come_from_the_library():
    assert not any("Laser" in data.get("categories", []) for _, _, data, _, _ in usable())


def test_lamps_known_from_their_manuals():
    par = ofl.profile("uking/par-light-b262", "7ch")
    assert par["kind"] == "par" and [par["channels"][c] for c in ("intensity", "red", "green", "blue")] == [1, 2, 3, 4] and par["width"] == 7
    spot = ofl.profile("lixada/mini-gobo-moving-head-light", "11ch")
    assert [spot["channels"][c] for c in ("pan", "pan_fine", "tilt", "tilt_fine", "color_wheel", "dimmer")] == [1, 2, 3, 4, 5, 8]
    assert spot["head"]["wheel"]["white"] == 7 and spot["head"]["wheel"]["red"] == 23 and spot["rest"] == {"shutter_x": 11}
    wash = ofl.profile("betopper/mini-moving-head-lm70s", "14ch")           # dimmer and strobe on one channel
    assert wash["dimmer_range"] == [8, 134]


@pytest.mark.parametrize("fixture, mode, said", [
    ("uking/par-light-b262x", None, "nie ma lampy"),
    ("betopper/mini-moving-head-lm70s", None, "wpisz mode: 9ch, 14ch"),
    ("betopper/mini-moving-head-lm70s", "7ch", "są: 9ch, 14ch"),
])
def test_a_wrong_name_or_mode_says_what_there_is(fixture, mode, said):
    with pytest.raises(settings.SettingsError, match=said):
        settings.check(room({"key": "x", "fixture": fixture, "address": 1} | ({"mode": mode} if mode else {})))


def test_two_makes_of_heads_in_one_room_each_go_their_own_way():
    rig = Rig.of(settings.check(room({"key": "a", "profile": "head_11ch", "address": 1}, {"key": "b", "fixture": "lixada/mini-gobo-moving-head-light", "mode": "11ch", "address": 21},
                                     {"key": "c", "fixture": "betopper/mini-moving-head-lm70s", "mode": "14ch", "address": 41})))
    red = {k: FixtureState(intensity=1.0, color=(1.0, 0.0, 0.0), target=(3.0, 2.0, 0.0)) for k in "abc"}
    out = to_dmx(red, rig, rig.cal)
    at = lambda key, name: out[rig.address(key, name) - 1]
    assert at("a", "color_wheel") == 10 and at("b", "color_wheel") == 23 and (at("c", "red"), at("c", "green")) == (255, 0)
    assert at("a", "shutter") == 255 and at("b", "shutter_x") == 11 and at("a", "dimmer") == at("b", "dimmer") == 255 and at("c", "dimmer") == 134
    for key in "abc":
        f = rig.fixtures[key]
        got = head_direction(f, rig.cal, at(key, "pan") << 8 | at(key, "pan_fine"), at(key, "tilt") << 8 | at(key, "tilt_fine"))
        way = tuple(t - p for t, p in zip((3.0, 2.0, 0.0), f.pos))
        size = sum(v * v for v in way) ** 0.5
        assert got == pytest.approx(tuple(v / size for v in way), abs=0.02), key


def test_the_simulator_reads_the_same():
    """Written for sim/decode.test.mjs, like test-vectors.json."""
    rig = Rig.of(settings.check(room({"key": "spot", "fixture": "lixada/mini-gobo-moving-head-light", "mode": "11ch", "address": 21},
                                     {"key": "wash", "fixture": "betopper/mini-moving-head-lm70s", "mode": "14ch", "address": 41}, SPARE)))
    cases = []
    for level in (0.0, 0.3, 0.75, 1.0):
        frame = {k: FixtureState(intensity=level, color=(0.0, 1.0, 0.0), target=(3.0, 2.0, 0.0)) for k in ("spot", "wash")}
        cases.append({"level": level, "dmx": list(to_dmx(frame, rig, rig.cal))})
    page = {k: v for k, v in rig_json(rig).items() if k in ("fixtures", "calibration")}
    (Path(__file__).resolve().parent.parent / "sim" / "test-vectors-ofl.json").write_text(json.dumps({"rig": page, "cases": cases}), encoding="utf-8")


@pytest.mark.parametrize("more, said", [
    ({"rest": {"strobe": 300}}, "rest"), ({"rest": {"red": 255}}, "gra program"), ({"dimmer_range": [134, 8]}, "dimmer_range"),
    ({"dimmer_range": True}, "dimmer_range"), ({"head": {"pan_range_deg": 540}}, "tylko w profilu głowy"),
])
def test_a_hand_written_profile_is_checked_too(more, said):
    data = room(SPARE)
    data["profiles"]["par_7ch"] = data["profiles"]["par_7ch"] | more
    with pytest.raises(settings.SettingsError, match=said):
        settings.check(data)


def test_search_finds_by_any_words():
    assert "betopper/mini-moving-head-lm70s" in ofl.search("LM70S Betopper") and ofl.search("") == [] and ofl.search("nie ma takiej") == []


def test_the_line_to_paste_works_as_it_is(capsys, monkeypatch):
    from lightshow import lampy
    checked = settings.check(copy.deepcopy(EXAMPLE))
    monkeypatch.setattr(settings, "read", lambda path=None: checked)
    assert lampy.main(["betopper/mini-moving-head-lm70s", "14ch"]) == 0
    said = capsys.readouterr().out
    entry = json.loads(next(row for row in said.splitlines() if row.strip().startswith("{")))
    got = settings.check(copy.deepcopy(EXAMPLE) | {"lamps": EXAMPLE["lamps"] + [entry]})          # its key and address are free
    assert got["lamps"][-1]["key"] == entry["key"] and f"adres DMX {entry['address']}" in said
    assert lampy.main(["betopper/mini-moving-head-lm70s"]) == 0 and "wybierz tryb" in capsys.readouterr().out
    assert lampy.main(["lm70s"]) == 0 and "9ch" in capsys.readouterr().out
    assert lampy.main(["nie", "ma"]) == 1 and lampy.main(["a/b"]) == 1 and lampy.main([]) == 1


def test_addresses_and_dip_switches():
    from lightshow import lampy
    taken = [{"key": "a", "start": 1, "width": 7}, {"key": "b", "start": 15, "width": 10}]
    assert lampy.free_address(taken, 7) == 31 and lampy.free_address([], 512) == 1 and lampy.free_address([{"key": "a", "start": 1, "width": 505}], 7) == 506
    with pytest.raises(ofl.NotThis):
        lampy.free_address([{"key": "a", "start": 1, "width": 512}], 1)
    assert lampy.switches(1) == [1] and lampy.switches(41) == [1, 4, 6] and lampy.switches(512) == []
