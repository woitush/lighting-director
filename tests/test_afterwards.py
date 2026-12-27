"""However the program ends, the home lamps go back to what they showed before it; and the ceiling is one lamp."""
import json
import os
import subprocess
import sys
import time

import pytest

from conftest import LIGHTS
from lightshow.afterwards import Keep, give_back
from lightshow.home import HomeLights
from lightshow.home_out import GoveeWalls
from lightshow.home_show import HomeShow
from test_ha import FAST, TOKEN, fake, frame, ha, play, rig, until           # noqa: F401  its fixtures
from test_home_out import WALLS, walls                                       # noqa: F401
from test_home_show import show



class Out:
    def __init__(self, *parts):
        self.parts = parts


def test_a_program_that_was_cut_off_leaves_a_note_and_the_helper_puts_the_lamps_back(walls, tmp_path):
    (hexa, glide), connect = walls
    before = [json.loads(json.dumps(l.state)) for l in (hexa, glide)]
    keep = Keep(tmp_path / "przed.json")
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.keep, part.now = keep, {"hexa": (1, 0, 0), "glide": (0, 1, 0)}
    part.start()
    assert until(lambda: glide.state["color"] == {"r": 0, "g": 255, "b": 0} and part.name in keep.read())
    part.end = lambda: None                                                  # the window closed: no time to put them back
    noted = keep.read()
    part.close()
    part._line.close()
    keep.put(part.name, noted[part.name]["was"])
    assert glide.state != before[1]
    assert give_back(keep, lambda: Out(GoveeWalls(WALLS, lambda _: None, connect)), lambda: None, lambda _: None)
    time.sleep(0.2)
    assert [hexa.state, glide.state] == before and not keep.path.exists()


def test_the_next_run_does_not_take_a_shows_colours_for_the_lamps_own(walls, tmp_path):
    (hexa, _), connect = walls
    keep = Keep(tmp_path / "przed.json")
    mine = json.loads(json.dumps(hexa.state))
    keep.put("Hexa i Glide", {"127.0.0.2": mine, "127.0.0.3": mine})
    keep.left = lambda name, **_: keep.read().get(name, {}).get("was")                           # nobody has put them back meanwhile
    hexa.state |= {"color": {"r": 9, "g": 9, "b": 9}}                        # still in the colour of the show
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.keep = keep
    part.start()
    assert until(lambda: part.working)
    part.close()
    time.sleep(0.1)
    assert hexa.state["color"] == mine["color"] and not keep.path.exists()


def test_the_strips_are_noted_while_they_play_and_stopped_by_the_helper(ha, fake, tmp_path):
    from lightshow.ha import HaLights
    one = ha()
    one.keep = Keep(tmp_path / "przed.json")
    one.start()
    assert until(lambda: "Listwy" in one.keep.read())
    told = []
    assert give_back(one.keep, lambda: Out(), lambda: HaLights.stop_only(fake.url, TOKEN), told.append)
    assert "stop" in fake.names() and told and not one.keep.path.exists()


def test_lamps_that_do_not_answer_stay_noted(tmp_path):
    class Part:
        name = "Spoty Hue"

        def back(self, was):
            raise OSError("cisza")
    keep = Keep(tmp_path / "przed.json")
    keep.put("Spoty Hue", {"a": 1})
    assert not give_back(keep, lambda: Out(Part()), lambda: None, lambda _: None, tries=1)
    assert keep.read()["Spoty Hue"]["was"] == {"a": 1}


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_the_helper_waits_for_the_end_of_the_program():
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    code = "import sys, time; from lightshow.afterwards import wait_for_end; wait_for_end(int(sys.argv[1])); print('koniec')"
    begun = time.monotonic()
    out = subprocess.run([sys.executable, "-c", code, str(program.pid)], capture_output=True, text=True, timeout=20)
    assert out.stdout.strip() == "koniec" and program.poll() is not None and time.monotonic() - begun > 1.0


# ---- the ceiling
def test_both_halves_of_the_ceiling_are_always_the_same(rig):
    shown, room = HomeShow(LIGHTS, rig), HomeLights(LIGHTS, rig)
    s = show()
    for n in range(300):
        now = shown.shine(s, 1 + n / 4)
        if now:
            assert now["listwa_d"] == now["listwa_b"], n
    uneven = frame(rig, (1.0, 0.0, 0.0))
    for key in ("head_1", "head_2", "par_rgb_a"):
        uneven[key].color = (0.0, 0.0, 1.0)
    goal = room.target(uneven)                                                # following the stage, too
    assert goal["listwa_d"] == goal["listwa_b"] != goal["podloga"]


def test_the_ceiling_gets_one_order_so_both_halves_change_together(ha, fake, rig):
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: len(fake.colours()) >= 4)
    orders = [body["entity_id"] for _, name, body, *_ in fake.calls if name == "light/turn_on"]
    assert ["light.przyklad_sufit_1", "light.przyklad_sufit_2"] in orders
    assert not {"light.przyklad_sufit_1", "light.przyklad_sufit_2"} & {k for k in orders if isinstance(k, str)}


# ---- a slow helper and a new show
def test_a_late_helper_never_ends_the_next_show(tmp_path, monkeypatch):
    keep = Keep(tmp_path / "przed.json")
    def noted_by(pid):
        monkeypatch.setattr(os, "getpid", lambda: pid)
        keep.put("Listwy", True)
        keep.put("Spoty Hue", {"a": 1})
    noted_by(2)                                                              # already the next program's
    told = []
    assert give_back(keep, lambda: Out(), lambda: told.append("stop"), lambda _: None, pid=1, tries=1) and not told
    assert set(keep.read()) == {"Listwy", "Spoty Hue"}
    keep.drop("Spoty Hue", 1)                                                # nor may it cross out what the next one noted
    assert "Spoty Hue" in keep.read()
    keep.drop("Spoty Hue", 2)
    assert give_back(keep, lambda: Out(), lambda: told.append("stop"), lambda _: None, pid=2, tries=1) and told == ["stop"]


def test_a_new_show_waits_until_the_old_one_was_put_back(ha, fake, tmp_path):
    keep = Keep(tmp_path / "przed.json")
    keep.put("Listwy", True)
    one = ha()
    one.keep = keep
    one.start()
    time.sleep(0.6)
    assert "start" not in fake.names()
    keep.drop("Listwy")                                                      # the helper is done
    assert until(lambda: one.active)
    assert keep.read()["Listwy"]["pid"] == os.getpid()


def test_putting_the_strips_back_may_take_longer_than_an_order(ha, fake, tmp_path):
    fake.slow = {"stop": 1.0}                                                # orders here give up after half a second
    one = ha()
    one.keep = Keep(tmp_path / "przed.json")
    one.start()
    assert until(lambda: one.active)
    one.close()
    assert not one.keep.path.exists()


# ---- found in a review
def test_the_note_is_written_before_the_first_change(walls, tmp_path):
    (hexa, glide), connect = walls
    keep, seen = Keep(tmp_path / "przed.json"), []

    def spying():
        line = connect()
        for name in ("turn", "brightness"):
            real = getattr(line, name)
            setattr(line, name, lambda *a, real=real: (seen.append("Hexa i Glide" in keep.read()), real(*a)))
        return line
    part = GoveeWalls(WALLS, lambda _: None, spying)
    part.keep = keep
    part.start()
    assert until(lambda: part.working)
    part.close()
    assert len(seen) >= 4 and all(seen)


def test_a_lamp_that_could_not_be_put_back_stays_noted(walls, tmp_path, monkeypatch):
    from lightshow.govee import Govee
    (hexa, glide), connect = walls
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.keep = Keep(tmp_path / "przed.json")
    part.start()
    assert until(lambda: part.working)
    real = Govee.restore
    monkeypatch.setattr(Govee, "restore", lambda self, address, was: real(self, address, was) if address != "127.0.0.2" else (_ for _ in ()).throw(OSError("cisza")))
    part.close()
    assert "Hexa i Glide" in part.keep.read()


def test_a_refused_key_is_no_success(ha, fake, tmp_path):
    from lightshow.ha import HaLights
    keep = Keep(tmp_path / "przed.json")
    keep.put("Listwy", True)
    fake.status = 401
    assert not give_back(keep, lambda: Out(), lambda: HaLights.stop_only(fake.url, TOKEN), lambda _: None, tries=1)
    assert "Listwy" in keep.read()
    fake.status, fake.answers["stop"] = 200, [{"zakonczono": False, "powod": "brak_sesji"}]
    assert give_back(keep, lambda: Out(), lambda: HaLights.stop_only(fake.url, TOKEN), lambda _: None, tries=1)


def test_the_helper_puts_back_a_note_of_a_very_long_show(tmp_path):
    keep = Keep(tmp_path / "przed.json")
    keep.put("Listwy", True)
    old = time.time() - 13 * 3600
    os.utime(keep.path, (old, old))
    assert keep.left("Listwy", 0.0) is None                                  # a new show does not trust it...
    told = []
    assert give_back(keep, lambda: Out(), lambda: told.append(1), lambda _: None, pid=os.getpid()) and told      # ...its own helper does


# ---- looked through again
class Lamps:
    """A kind of home lamp for the helper; `back` does what the test wants."""

    def __init__(self, name, back):
        self.name, self.was, self._back = name, {}, back

    def back(self, was):
        self.was = was
        self._back()


def test_a_note_read_while_another_program_writes_it_is_never_empty(tmp_path):
    path = tmp_path / "przed.json"
    keep = Keep(path)
    keep.put("Spoty Hue", {"a": 1})
    code = ("import sys, time; from pathlib import Path; from lightshow.afterwards import Keep; k = Keep(Path(sys.argv[1])); end = time.time() + 1.5\n"
            "while time.time() < end: k.put('Listwy', True)")
    writer = subprocess.Popen([sys.executable, "-c", code, str(path)], stderr=subprocess.PIPE, text=True)
    empty = 0
    while writer.poll() is None:
        empty += "Spoty Hue" not in keep.read()
        time.sleep(0.001)
    assert (empty, writer.returncode) == (0, 0), writer.stderr.read()


def test_a_missing_key_or_a_bad_file_does_not_hold_up_the_other_lamps(tmp_path):
    keep, done, made = Keep(tmp_path / "przed.json"), [], []
    keep.put("Listwy", True)
    keep.put("Hexa i Glide", {"a": 1})

    def make_out():
        made.append(1)
        if len(made) == 1:
            raise ValueError("plik")
        return Out(Lamps("Hexa i Glide", lambda: done.append(1)))

    def no_key():
        raise SystemExit("Brak pliku z kluczem")
    assert not give_back(keep, make_out, no_key, lambda _: None, tries=2)
    assert done == [1] and set(keep.read()) == {"Listwy"}


def test_the_lamps_do_not_wait_for_home_assistant(tmp_path):
    keep, begun = Keep(tmp_path / "przed.json"), time.monotonic()
    keep.put("Listwy", True)
    keep.put("Spoty Hue", {"a": 1})
    when = []
    assert give_back(keep, lambda: Out(Lamps("Spoty Hue", lambda: when.append(time.monotonic() - begun))), lambda: time.sleep(1.0), lambda _: None)
    assert when[0] < 0.7


def test_the_helper_lets_go_of_what_the_next_show_took_over(tmp_path):
    keep, touched = Keep(tmp_path / "przed.json"), []
    keep.put("Spoty Hue", {"a": 1}, pid=1)

    def make_out():                                                          # meanwhile the next program took the note over
        keep.put("Spoty Hue", {"a": 1}, pid=2)
        return Out(Lamps("Spoty Hue", lambda: touched.append(1)))
    give_back(keep, make_out, lambda: None, lambda _: None, pid=1, tries=1)
    assert not touched and keep.read()["Spoty Hue"]["pid"] == 2


@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_a_show_longer_than_half_a_day_is_not_forgotten_at_its_end(tmp_path):
    from lightshow.afterwards import wait_for_end
    keep = Keep(tmp_path / "przed.json")
    program = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    keep.put("Spoty Hue", {"a": 1}, pid=program.pid)
    old = time.time() - 13 * 3600
    os.utime(keep.path, (old, old))
    wait_for_end(program.pid, lambda: keep.fresh(program.pid), 0.2)
    assert keep.left("Spoty Hue", 0.0) == {"a": 1}                            # a program started right after it must not read the show's colours


def test_lamps_left_by_a_cut_off_run_and_never_reached_stay_noted_by_the_next(tmp_path, monkeypatch):
    monkeypatch.setattr("lightshow.home_out.RETRY_S", 0.05)
    keep = Keep(tmp_path / "przed.json")
    keep.put("Hexa i Glide", {"127.0.0.2": {"onOff": 1}}, pid=1)
    monkeypatch.setattr(keep, "left", lambda name, **_: keep.read().get(name, {}).get("was"))

    def nobody():
        raise OSError("brak sieci")
    part, said = GoveeWalls(WALLS, lambda text: said.append(text), nobody), []
    part.keep = keep
    part.start()
    assert until(lambda: said)
    part.close()
    assert keep.read()["Hexa i Glide"] == {"pid": os.getpid(), "was": {"127.0.0.2": {"onOff": 1}}}      # so this program's helper goes on trying


def test_a_program_closed_while_it_waits_for_the_last_ones_helper_touches_nothing(walls, tmp_path):
    (hexa, glide), connect = walls
    keep = Keep(tmp_path / "przed.json")
    keep.put("Hexa i Glide", {"127.0.0.2": hexa.state}, pid=1)
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.keep = keep
    part.start()
    time.sleep(0.3)
    begun = time.monotonic()
    part.close()
    assert time.monotonic() - begun < 1.0 and not hexa.log and not glide.log
    assert keep.read()["Hexa i Glide"]["pid"] == 1


def test_a_lamp_gone_silent_stays_noted_and_only_that_one(walls, tmp_path, monkeypatch):
    from lightshow.govee import Govee
    (hexa, glide), connect = walls
    was = json.loads(json.dumps(glide.state))
    part = GoveeWalls(WALLS, lambda _: None, connect)
    part.keep = Keep(tmp_path / "przed.json")
    part.start()
    assert until(lambda: part.working)
    real = Govee.status
    monkeypatch.setattr(Govee, "status", lambda self, address, **k: None if address == "127.0.0.3" else real(self, address, **k))
    part.close()
    assert part.keep.read()["Hexa i Glide"]["was"] == {"127.0.0.3": was}


def test_nobody_waits_for_a_helper_that_gave_up(tmp_path):
    keep = Keep(tmp_path / "przed.json")
    keep.put("Hexa i Glide", {"a": 1}, pid=1)
    silent = type("Part", (), {"name": "Hexa i Glide", "back": lambda self, was: (_ for _ in ()).throw(OSError("cisza"))})()
    assert not give_back(keep, lambda: type("Out", (), {"parts": [silent]})(), lambda: None, lambda _: None, tries=1, pid=1)
    begun = time.monotonic()
    assert keep.left("Hexa i Glide", 5.0) == {"a": 1} and time.monotonic() - begun < 1.0
