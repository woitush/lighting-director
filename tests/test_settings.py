"""The settings file: what a stranger gets without touching it, what they may write, and what they are told when it is wrong."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from conftest import EXAMPLE, ROOT
from lightshow import settings
from lightshow.effects import FixtureState
from lightshow.engine import render, to_dmx
from lightshow.grid import Grid
from lightshow.live import Live
from lightshow.rig import Rig
from lightshow.safety import guard
from lightshow.show import Item, Show
from lightshow.autoloops_bank import autoloop_bank

GRID = Grid(bpm=120.0, first_beat=0.0)
LASERS_AND_SMOKE = [*range(160, 168), *range(170, 182), *range(190, 197)]          # places in the frame


@pytest.fixture
def plain():
    """The example exactly as it is in the repository."""
    return Rig.load(ROOT / "przyklad" / "ustawienia.json")


def everything(*items):
    return Show({"path": "x.wav", "length_s": 60.0}, GRID, [Item("reczne", effect, a, b, params) for effect, a, b, params in items])


# ---- safe unless asked otherwise
def test_the_example_lights_nothing_real_and_allows_nothing_dangerous():
    got = settings.check(copy.deepcopy(EXAMPLE))
    assert not any(got["output"].values()) and not any(got["allow"].values())


def test_what_is_left_out_is_off():
    short = {k: v for k, v in EXAMPLE.items() if k not in ("output", "allow", "home", "virtualdj", "head", "furniture", "pipes")}
    got = settings.check(short)
    assert set(got["output"]) == set(settings.OUTPUTS) and not any(got["output"].values())
    assert set(got["allow"]) == set(settings.ALLOW) and not any(got["allow"].values())


@pytest.mark.parametrize("value", ["false", "true", 1, 0, "tak", None])
def test_only_a_plain_true_switches_something_on(value):
    for part, name in (("output", "stage"), ("allow", "lasers")):
        with pytest.raises(settings.SettingsError, match="true albo false"):
            settings.check(EXAMPLE | {part: {name: value}})


def test_smoke_and_lasers_that_are_not_allowed_stay_dark_on_the_lamps_and_on_the_screen(plain):
    plain.cal["lasers"]["approved"] = [{"laser": "laser_green", "channels": {"1": 255}}]         # even with a look written down
    live = Live(everything(("laser", 1, 3, {"laser": "laser_green"}), ("fog", 1, 3, {"level": 1.0})), plain, plain.cal, code="1")
    live.transport.set(0.5, True, now=0.0)
    live.op.press("fog", 0.0)
    for n in range(40):
        live.op.keepalive("fog", n / 40)
        sim, lamps = live.frames(n / 40)
        assert not any(sim[k] or lamps[k] for k in LASERS_AND_SMOKE)
    assert not any(guard(bytes([255]) * 512, plain.cal, plain)[k] for k in LASERS_AND_SMOKE)


def test_a_still_in_the_editor_shows_no_smoke_or_laser_either(plain):
    live = Live(everything(), plain, plain.cal, code="1")
    frame = render(everything(("laser", 1, 3, {"laser": "laser_green"}), ("fog", 1, 3, {"level": 1.0})), plain, 0.5)
    assert frame["fog"].intensity == 1.0 and not any(to_dmx(frame, plain, live.sim_cal)[k] for k in LASERS_AND_SMOKE)


def flashes(live, seconds, each=None):
    """How often the brightest lamp of the frame goes from dark to light."""
    count, was = 0, True
    for n in range(int(seconds * 40)):
        now = n / 40
        live.transport.set(now, True, now=now)
        if each:
            each(now)
        frame = live.frames(now)[0]
        lit = frame[0] > 60                                                        # the dimmer of the first small PAR
        count, was = count + (lit and not was), lit
    return count


STROBE = ("strobe", 1, 5, {"fixtures": ["par_rgb_a", "par_rgb_b"], "hz": 10.0, "level": 1.0})


def test_a_strobe_that_is_not_allowed_is_a_steady_light(plain):
    live = Live(everything(STROBE), plain, plain.cal, code="1")
    assert flashes(live, 4) == 0 and live.frames(4.0)[0][0] == 255
    live = Live(everything(STROBE), Rig.load(), Rig.load().cal, code="1")            # the tests' room allows it
    assert flashes(live, 4) > 20


@pytest.mark.parametrize("way", ["panel", "look", "autoloop"])
def test_no_way_to_a_strobe_goes_round_the_settings(plain, way):
    bank = {b: [None] * 32 for b in "1234"}
    bank["1"][0] = {"name": "S", "mode": "hold", "parts": [{"set": "strobe", "fixtures": ["par_rgb_a"], "hz": 10}]}
    live = Live(everything(), plain, plain.cal, code="1", bank=bank, autoloops=autoloop_bank())

    def each(now):
        if way == "panel":
            live.op.press("strobe", now)
        elif way == "look":
            live.looks.press("1", 0, now)
    if way == "autoloop":
        live.autoloops.play("dynamic", 2)                                           # "Strobe Drop": four beats of strobe at bar 16
        live.autoloops.set_repeat(True)
        slow = [i for i, loop in enumerate(live.autoloops.bank["dynamic"]) if loop["strobe"] == "end16"]
        assert 2 in slow
        assert flashes(live, 34) <= 34 * 3
    else:
        assert flashes(live, 3, each) == 0


def test_flashing_through_brightness_alone_is_held_to_three_a_second(plain):
    blink = [("hit", 1 + n / 16, 1 + n / 16 + 1 / 32, {"fixtures": [k for k in plain.fixtures if k.startswith(("par", "cob"))]}) for n in range(80)]
    live = Live(everything(*blink), plain, plain.cal, code="1")
    assert flashes(live, 10) <= 5                                                   # at first, until it is noticed


@pytest.mark.parametrize("lamps", [["cob_1", "cob_2"], ["par_rgb_a"], ["head_1"]])
def test_no_single_lamp_flashes_fast_either(plain, lamps):
    blink = [("hit", 1 + n / 16, 1 + n / 16 + 1 / 32, {"fixtures": lamps}) for n in range(80)]
    live = Live(everything(*blink), plain, plain.cal, code="1")
    place, count, was = plain.address(lamps[0], "dimmer" if lamps[0] == "head_1" else "intensity") - 1, 0, True
    for n in range(400):
        live.transport.set(n / 40, True, now=n / 40)
        lit = live.frames(n / 40)[1][place] > 60
        count, was = count + (lit and not was), lit
    assert count <= 5


# ---- one's own lamps
def test_a_lamp_goes_where_the_file_says():
    mine = copy.deepcopy(EXAMPLE)
    mine["lamps"] = [{"key": "moja", "profile": "prosty", "address": 300, "x": 1, "y": 1}]
    mine["profiles"]["prosty"] = {"kind": "par", "channels": {"green": 1, "red": 2, "blue": 3}}
    rig = Rig.of(settings.check(mine))
    assert list(rig.fixtures) == ["moja"] and rig.fog is None and rig.fixtures["moja"].pos[2] == pytest.approx(2.7)
    dmx = to_dmx({"moja": FixtureState(intensity=0.5, color=(1.0, 0.0, 0.0))}, rig, rig.cal)
    assert dmx[300] == 128 and sum(dmx) == 128                                      # no dimmer of its own: the colour carries the level


def wrong(change) -> str:
    data = copy.deepcopy(EXAMPLE)
    change(data)
    with pytest.raises(settings.SettingsError) as error:
        settings.check(data)
    return str(error.value)


@pytest.mark.parametrize("change, said", [
    (lambda d: d["lamps"][3].update(address=2), "wspólny kanał DMX"),
    (lambda d: d["lamps"][3].update(address=510), "od 1 do 506"),
    (lambda d: d["lamps"][3].update(x=70), "wewnątrz pokoju"),
    (lambda d: d["lamps"][3].update(profile="brak"), "nie ma profilu „brak”"),
    (lambda d: d["lamps"][3].update(key="par_rgb_a"), "dwa razy"),
    (lambda d: d["profiles"]["par_7ch"].update(kind="parr"), "kind musi być"),
    (lambda d: d["profiles"]["par_7ch"]["channels"].pop("red"), "brakuje kanałów red"),
    (lambda d: d["profiles"]["par_7ch"]["channels"].update(red=1), "ten sam numer"),
    (lambda d: d.update(room={"width_m": "6", "depth_m": 4, "ceiling_m": 2}), "w metrach"),
    (lambda d: d.update(lamps=[]), "co najmniej jedną lampę"),
    (lambda d: d["allow"].update(laser=True), "nie ma włącznika „laser”"),
    (lambda d: d.update(laser_looks=[{"laser": "laser_green", "channels": {"9": 1}}]), "laser_looks"),
    (lambda d: d["head"].update(shutter_open=300), "shutter_open"),
    (lambda d: d["head"]["wheel"].update(red=256), "od 0 do 255"),
    (lambda d: d.update(fog={"on": "255"}), "fog.on"),
    (lambda d: d.update(alow={"strobe": True}), "nieznane części: alow"),
    (lambda d: d["home"]["lights"].append({"key": "x", "kind": "spot", "pos": [1, 2]}), "home.lights"),
])
def test_a_mistake_is_named_in_plain_words(change, said):
    assert said in wrong(change)


def test_a_file_that_is_not_json_names_the_line(tmp_path):
    bad = tmp_path / "ustawienia.json"
    bad.write_text('{\n "room": {"width_m": 5.0,}\n}', encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="linia 2"):
        settings.read(bad)
    with pytest.raises(settings.SettingsError, match="Nie da się otworzyć"):
        settings.read(tmp_path / "nie-ma.json")


def test_a_block_pasted_twice_does_not_win_without_a_word(tmp_path):
    twice = tmp_path / "ustawienia.json"
    twice.write_text('{"allow": {"lasers": false}, "allow": {"lasers": true}}', encoding="utf-8")
    with pytest.raises(settings.SettingsError, match="dwa razy"):
        settings.read(twice)


def test_the_first_start_gives_a_file_of_ones_own_and_never_writes_over_it(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA", tmp_path / "dane")
    monkeypatch.setattr(settings, "FILE", tmp_path / "dane" / "ustawienia.json")
    settings.begin(say=lambda _: None)
    assert json.loads(settings.FILE.read_text(encoding="utf-8")) == EXAMPLE
    settings.FILE.write_text("moje", encoding="utf-8")
    settings.begin(say=lambda _: None)
    assert settings.FILE.read_text(encoding="utf-8") == "moje"


PLAY = """
import json
from lightshow import example, settings
from lightshow.agent_words import vocabulary
from lightshow.autoloops import load_bank as loops
from lightshow.generate import STYLES, generate
from lightshow.live import Live
from lightshow.looks import load_bank
from lightshow.moves import MOTIONS, POSITIONS
from lightshow.rig import Rig
rig = Rig.load(); bank = loops(rig)
show = example.show(rig, bank)
live = Live(show, rig, rig.cal, bank=load_bank(settings.DATA / "brak.json", rig), autoloops=bank)
lit = 0
for n in range(0, 160 * 4):
    live.transport.set(n / 4, True, now=n / 4)
    sim, lamps = live.frames(n / 4)
    lit += any(sim)
for style in STYLES:
    generate("inny.wav", example.sections(), example.GRID, rig, bank, style)
for name in bank:
    for index in range(len(bank[name])):
        live.autoloops.play(name, index); live.frames(200 + index)
live.autoloops.stop()
for position in POSITIONS:
    for motion in MOTIONS:
        live.set_preview({"position": position, "motion": motion, "cycle": 2, "phase": "wave", "size": "medium"}, 300.0); live.frames(300.1)
live.set_preview(None, 301.0)
for name in ("flash", "strobe", "blackout", "fog"):
    live.op.press(name, 400.0); live.frames(400.1); live.op.release(name, 400.2)
live.event(401.0, live.frames(401.0)[0])
vocabulary(bank, list(STYLES), rig)
print(json.dumps({"lit": lit, "lamps": len(rig.fixtures)}))
"""


def _room(lamps: list[dict]) -> dict:
    return EXAMPLE | {"lamps": [{"y": 1.0} | lamp for lamp in lamps], "home": {}}


@pytest.mark.parametrize("lamps", [
    [{"key": "jedyna", "profile": "par_7ch", "address": 1, "x": 3}],
    [{"key": "glowa", "profile": "head_11ch", "address": 1, "x": 3}, {"key": "cob", "profile": "cob_2ch", "address": 20, "x": 5}],
    [{"key": f"par{n}", "profile": "par_7ch", "address": 1 + 7 * n, "x": 0.5 * n} for n in range(12)]
    + [{"key": f"g{n}", "profile": "head_11ch", "address": 100 + 11 * n, "x": 0.8 * n, "y": 3.0} for n in range(7)]
    + [{"key": f"c{n}", "profile": "cob_2ch", "address": 200 + 2 * n, "x": n, "y": 4.0} for n in range(3)],
], ids=["one PAR", "a head and a COB", "twenty-two lamps"])
def test_the_whole_program_plays_with_any_number_of_lamps(lamps, tmp_path):
    (tmp_path / "ustawienia.json").write_text(json.dumps(_room(lamps)), encoding="utf-8")
    env = os.environ | {"LIGHTSHOW_DATA": str(tmp_path), "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-c", PLAY], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout.splitlines()[-1])
    assert got["lamps"] == len(lamps) and got["lit"] > 300


START = """
import json
from lightshow import live as program
found = []
def server(live, host, port, lamps=None):
    found.append(live)
    raise SystemExit("far enough")
program.make_live_server = server
try:
    program.main(["--port", "0"])
except SystemExit as end:
    assert str(end) == "far enough", end
live = found[0]
assert live.show.track["beats"]["kick"], "the start listens to its track"
lit = worst = 0
for sense in (0.5, 1.0):
    live.show.track["sense"] = sense
    up, on = [], True
    for n in range(60 * 40, 100 * 40):
        live.transport.set(n / 40, True, now=n / 40)
        sim, _ = live.frames(n / 40)
        lit += any(sim)
        if sim[0] > 60 and not on:
            up.append(n / 40)
        on = sim[0] > 60
    worst = max([worst, *(sum(t <= u < t + 1 for u in up) for t in up)])
print(json.dumps({"lit": lit, "worst": worst}))
"""


@pytest.mark.parametrize("pars, heads", [(1, 0), (2, 0), (3, 1), (4, 2), (5, 0), (0, 2), (6, 0), (8, 0)])
def test_the_program_starts_with_any_number_of_lamps(pars, heads, tmp_path):
    lamps = [{"key": f"p{n}", "profile": "par_7ch", "address": 1 + 10 * n, "x": 0.5 + 0.5 * n} for n in range(pars)]
    lamps += [{"key": f"g{n}", "profile": "head_11ch", "address": 200 + 20 * n, "x": 1.0 + n, "y": 3.0} for n in range(heads)]
    (tmp_path / "ustawienia.json").write_text(json.dumps(_room(lamps) | {"virtualdj": {}}), encoding="utf-8")
    env = os.environ | {"LIGHTSHOW_DATA": str(tmp_path), "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-c", START], cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    got = json.loads(done.stdout.splitlines()[-1])
    assert got["lit"] > 1000 and got["worst"] <= 5         # as with six PARs (measured: 4 or 5): one lamp does not get everybody's hits


def test_the_checking_command_says_what_it_understood(tmp_path, capsys):
    from lightshow.sprawdz import main
    assert main([str(ROOT / "przyklad" / "ustawienia.json")]) == 0
    said = capsys.readouterr().out
    assert "Lampy: 15" in said and "może zapalić po starcie z --lampy: nic" in said and "Dozwolone: nic" in said and "poprawny" in said
    bad = tmp_path / "zly.json"
    bad.write_text(json.dumps(EXAMPLE | {"lamps": []}), encoding="utf-8")
    assert main([str(bad)]) == 1 and "co najmniej jedną lampę" in capsys.readouterr().out
