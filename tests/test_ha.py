"""LED strips through Home Assistant, against a stand-in server: no real lamp is ever touched here."""
import colorsys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import LIGHTS, MOVE
from lightshow.effects import HEADS, PARS, FixtureState
from lightshow.ha import LAMPS, HaLights, load_key, setup
from lightshow.live import FPS, Live
from lightshow.rig import Rig
from lightshow.show import load_show

TOKEN = "sekret-do-testu"
ALL = list(LAMPS)
FAST = {"pulse_s": 0.05, "silence_s": 0.4, "retry_s": 0.05, "settle_s": 0.05, "timeout_s": 0.5, "pace": 0.05}


class Fake:
    """Answers like Home Assistant's REST API; `answers` can be changed by a test."""

    def __init__(self):
        self.calls, self.lock = [], threading.Lock()
        self.answers = {"start": [{"gotowe": True, "powod": "", "encje": ALL}], "sygnal": [{"trwa": True, "powod": ""}],
                        "stop": [{"zakonczono": True, "przywrocono": ALL, "powod": ""}]}
        self.status, self.redirect = 200, None
        self.states: dict[str, dict] = {}
        self.slow: dict[str, float] = {}
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                name = self.path.split("?")[0].removeprefix("/api/services/").replace("script/pokaz_swiatel_", "")
                with fake.lock:
                    fake.calls.append((time.monotonic(), name, body, self.headers["Authorization"], self.path))
                    queue = fake.answers.get(name)
                    answer = (queue.pop(0) if len(queue) > 1 else queue[0]) if queue else None
                time.sleep(fake.slow.get(name, 0.0))
                if fake.redirect:
                    self.send_response(302); self.send_header("Location", fake.redirect); self.end_headers(); return
                out = json.dumps({"changed_states": [], "service_response": answer} if queue else []).encode()
                self.send_response(fake.status); self.send_header("Content-Length", str(len(out))); self.end_headers()
                self.wfile.write(out)

            def do_GET(self):                              # reading only: what `setup` does
                out = json.dumps(fake.states.get(self.path.rsplit("/", 1)[-1], {"state": "on"})).encode() if self.headers["Authorization"] == f"Bearer {TOKEN}" else b"{}"
                self.send_response(fake.status); self.send_header("Content-Length", str(len(out))); self.end_headers()
                self.wfile.write(out)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def names(self):
        with self.lock:
            return [c[1] for c in self.calls]

    def colours(self, entity=None):
        with self.lock:
            out = []                                       # an order for two lamps counts as one for each
            for at, name, body, *_ in self.calls:
                ids = body.get("entity_id")
                out += [(at, body | {"entity_id": k}) for k in (ids if isinstance(ids, list) else [ids]) if name == "light/turn_on" and entity in (None, k)]
            return out


@pytest.fixture(scope="module")
def rig():
    return Rig.load()


@pytest.fixture
def fake():
    fake = Fake()
    yield fake
    fake.server.shutdown()


@pytest.fixture
def ha(fake, rig):
    made = []

    def make(**more):
        made.append(HaLights(fake.url, TOKEN, rig, say=lambda text: made[0].said.append(text), **(FAST | more)))
        made[0].said = []
        return made[0]
    yield make
    for one in made:
        one.close()


def frame(rig, color=(1.0, 0.0, 0.0), level=1.0):
    out = {k: FixtureState() for k in rig.fixtures}
    for k in (*PARS, *HEADS):
        out[k] = FixtureState(intensity=level, color=color)
    return out


def play(one, picture, seconds, start=0.0):
    for n in range(int(seconds * 40)):
        one.see(picture, start + n / 40)


def until(what, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


def test_nothing_is_sent_before_home_assistant_is_ready(ha, fake, rig):
    fake.answers["start"] = [{"gotowe": False, "powod": "zajete", "encje": []}] * 3 + [{"gotowe": True, "powod": "", "encje": ALL}]
    one = ha()
    play(one, frame(rig), 3)
    one.start()
    assert until(lambda: len(fake.colours()) == len(ALL))
    names = fake.names()
    assert names[:4] == ["start"] * 4 and names.index("light/turn_on") > 3


@pytest.mark.parametrize("answer", [{"gotowe": False, "powod": "brak_lamp", "encje": []}, {}, None, {"gotowe": "true", "encje": ALL}])
def test_a_refusal_or_an_empty_answer_means_no_lamps_and_no_stop(ha, fake, rig, answer):
    fake.answers["start"] = [answer]
    one = ha()
    play(one, frame(rig), 3)
    one.start()
    assert until(lambda: one.said)
    time.sleep(0.2)
    one.close()
    assert fake.names() == ["start"]                       # stop would "restore" lamps nobody touched


def test_a_session_left_by_a_crash_is_ended_first(ha, fake, rig):
    fake.answers["start"] = [{"gotowe": False, "powod": "juz_trwa", "encje": []}, {"gotowe": True, "powod": "", "encje": ALL}]
    one = ha()
    one.start()
    assert until(lambda: one.active)
    assert fake.names()[:3] == ["start", "stop", "start"]


def test_only_the_lamps_both_sides_agreed_on(ha, fake, rig):
    fake.answers["start"] = [{"gotowe": True, "powod": "", "encje": ["light.przyklad_podloga", "light.inny_pokoj", "lock.drzwi"]}]
    one = ha()
    play(one, frame(rig), 3)
    one.start()
    assert until(lambda: fake.colours())
    time.sleep(0.3)
    assert {body["entity_id"] for _, body in fake.colours()} == {"light.przyklad_podloga"}


def test_heartbeat_can_add_a_returning_strip_and_blackout_uses_turn_off(ha, fake, rig):
    a, b = ALL[:2]
    fake.answers["start"] = [{"gotowe": True, "encje": [a]}]
    one = ha()
    play(one, frame(rig), 1.0)
    one.start()
    assert until(lambda: fake.colours(a))
    assert not fake.colours(b)
    fake.answers["sygnal"] = [{"trwa": True, "encje": [a, b]}]
    assert until(lambda: fake.colours(b))
    assert fake.colours(b)[-1][1]["hs_color"] == fake.colours(a)[-1][1]["hs_color"]
    one.blackout(True)
    assert until(lambda: any(name == "light/turn_off" and body["entity_id"] == [a, b]
                             for _, name, body, *_ in fake.calls))
    n = len(fake.colours(b))
    one.blackout(False)
    assert until(lambda: len(fake.colours(b)) > n)
    fake.answers["sygnal"] = [{"trwa": True, "encje": [b]}]
    assert until(lambda: one._allowed == [b] and one.shown[LAMPS[a]["home"]] == (0, 0, 0))


def test_colour_and_brightness_follow_the_show_and_never_go_fully_dark(ha, fake, rig):
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: len(fake.colours()) == len(ALL))
    first = {body["entity_id"]: body for _, body in fake.colours()}
    assert first["light.przyklad_podloga"]["hs_color"] == [0, 100] and first["light.przyklad_podloga"]["brightness_pct"] >= 60
    assert first["light.przyklad_ekran"]["rgb_color"] == [255, 0, 0] and "hs_color" not in first["light.przyklad_ekran"]
    play(one, frame(rig, level=0.0), 8, 10)
    assert until(lambda: len(fake.colours("light.przyklad_podloga")) >= 2)
    time.sleep(0.2)
    last = fake.colours("light.przyklad_podloga")[-1][1]
    assert last["brightness_pct"] == 5 and last["hs_color"] == [0, 100]      # dim, in the last colour


def test_each_lamp_keeps_its_pace_and_gets_only_the_newest_colour(ha, fake, rig):
    one = ha()                                                                 # pace 0.05: 3 s is 0.15 s, 6 s is 0.3 s
    sent, post = [], one._post

    def noted(service, body, timeout=None):               # when an order leaves, not when a busy computer hands it over
        if service == "light/turn_on":
            sent.append((time.monotonic(), body["entity_id"]))
        return post(service, body, timeout)
    one._post = noted
    one.start()
    assert until(lambda: one.active)
    end, n = time.monotonic() + 2.5, 0
    while time.monotonic() < end:
        play(one, frame(rig, colorsys.hsv_to_rgb(n * 0.29 % 1, 1, 1)), 3, n * 10)
        time.sleep(0.1)                                   # let the sender have its turn
        n += 1
    for entity, lamp in LAMPS.items():
        times = [t for t, to in sent if entity == to or entity in to and isinstance(to, list)]
        assert len(times) >= 3 and len(fake.colours(entity)) >= 3
        assert min(b - a for a, b in zip(times, times[1:])) >= lamp["every_s"] * 0.05 * 0.8


def test_the_monitor_lamp_gets_its_level_inside_the_colour(ha, fake, rig):
    """Govee's cloud counts colour and brightness as two orders: brightness goes once, and takes its time from the limit."""
    one = ha()                                                                 # pace 0.05: 6 s is 0.3 s
    one.start()
    assert until(lambda: one.active)
    for n, level in enumerate((1.0, 0.5, 0.0, 1.0)):
        play(one, frame(rig, level=level), 8, n * 10)
        time.sleep(0.7)
    got = fake.colours("light.przyklad_ekran")
    assert len(got) >= 3 and [("brightness_pct" in body) for _, body in got] == [True] + [False] * (len(got) - 1)
    assert got[0][1]["brightness_pct"] == 100 and got[1][0] - got[0][0] >= 0.6 * 0.8
    reds = [body["rgb_color"][0] for _, body in got]
    assert max(reds) > 240 and 10 <= min(reds) <= 16                           # dim, never off


def test_a_steady_colour_is_sent_once(ha, fake, rig):
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: len(fake.colours()) == len(ALL))
    time.sleep(0.8)
    assert len(fake.colours()) == len(ALL)


def test_when_someone_turns_the_room_off_the_show_lets_go_for_good(ha, fake, rig):
    fake.answers["sygnal"] = [{"trwa": True, "powod": ""}, {"trwa": False, "powod": "zgaszono"}]
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: "stop" in fake.names())
    sent = len(fake.colours())
    play(one, frame(rig, (0.0, 1.0, 0.0)), 6, 20)
    time.sleep(0.6)
    assert len(fake.colours()) == sent and fake.names().count("start") == 1 and not one.active
    one.close()
    assert fake.names().count("stop") == 1
    assert any("zgas" in text for text in one.said)


def test_without_home_assistant_the_lamps_are_let_go_and_nothing_waits(ha, fake, rig):
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: one.active)
    fake.status = 500
    assert until(lambda: not one.active)
    sent = len(fake.colours())
    t = time.perf_counter()
    play(one, frame(rig, (0.0, 1.0, 0.0)), 6, 20)
    assert time.perf_counter() - t < 1.0                    # the show's own thread never waits for the network
    fake.status = 200
    time.sleep(0.4)
    assert len(fake.colours()) == sent


def test_the_end_comes_after_the_last_colour(ha, fake, rig):
    one = ha()
    play(one, frame(rig), 6)
    one.start()
    assert until(lambda: len(fake.colours()) == len(ALL))
    one.close()
    names = fake.names()
    assert names[-1] == "stop" and names.count("stop") == 1
    stopped = fake.calls[-1][0]
    assert stopped - fake.colours()[-1][0] >= 0.05


def test_the_key_goes_nowhere_else(ha, fake, rig, capsys):
    other = Fake()
    fake.redirect = other.url + "/api/services/light/turn_on"
    one = ha()
    one.start()
    assert until(lambda: one.said)
    one.close()
    assert other.calls == []                                # a redirect would hand the key to another machine
    assert TOKEN not in " ".join(one.said) + capsys.readouterr().out + repr(one)
    assert all(c[3] == f"Bearer {TOKEN}" for c in fake.calls)
    other.server.shutdown()


def test_the_key_file(tmp_path):
    path = tmp_path / "ha.json"
    with pytest.raises(SystemExit, match="Brak pliku"):
        load_key(path)
    for bad in ("{", "[]", '{"url": "http://x"}', '{"url": "ftp://x", "token": "abc"}', '{"url": "http://x", "token": ""}'):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(SystemExit) as error:
            load_key(path)
        assert "abc" not in str(error.value)
    path.write_text('\ufeff{"url": "http://192.168.0.10/", "token": " abc "}', encoding="utf-8")   # Notepad adds a mark
    assert load_key(path) == ("http://192.168.0.10", "abc")


def test_a_refused_key_is_called_that(ha, fake, rig):
    fake.status = 401
    one = ha()
    one.start()
    assert until(lambda: one.said)
    assert "klucz" in one.said[0] and fake.names() == ["start"]


def test_the_owner_types_the_key_in_himself(fake, tmp_path, capsys):
    path = tmp_path / "prywatne" / "ha.json"
    fake.status = 401
    with pytest.raises(SystemExit, match="odrzucił"):
        setup(path, fake.url, ask=lambda _: TOKEN)
    assert not path.exists()                                # a wrong key is not kept
    fake.status = 200
    setup(path, fake.url, ask=lambda _: f" {TOKEN}\n")
    assert load_key(path) == (fake.url, TOKEN)
    assert TOKEN not in capsys.readouterr().out
    assert fake.calls == []                                 # only reading: no script, no lamp


def test_the_program_shows_it_every_frame_and_is_unchanged_without_it(rig):
    live = Live(load_show(MOVE), rig, rig.cal, code="1234")
    assert live.ha is None
    plain = live.frames(1.0)
    seen = []
    live.ha = type("Spy", (), {"see": lambda self, state, now, own: seen.append(now), "look": lambda self, frame: None})()
    assert live.frames(1.0) == plain and len(seen) == 1


def future(rig, moments):
    """frame(s) for `ahead`: moments = [(from second, colour, level), ...]; `clock` moves it on."""
    clock = {"t": 0.0}

    def at(s):
        t = clock["t"] + s
        colour, level = [(c, l) for start, c, l in moments if t >= start][-1]
        return frame(rig, colour, level), 0.5
    return at, clock


def run_show(one, at, clock, seconds, speed=20.0):
    """Plays `seconds` of the show `speed` times faster than real (pace in FAST does the same for the limits)."""
    begun = time.monotonic()
    while (t := (time.monotonic() - begun) * speed) < seconds:
        clock["t"] = t
        one.ahead(at)
        time.sleep(0.005)
    return begun


def orders_in_show_time(monkeypatch, rig, at, clock, seconds):
    """[(second of the show, order)] of what the sender decides, on a clock of its own: a busy computer cannot shift it."""
    one, sent = HaLights("", "", rig), []
    monkeypatch.setattr("lightshow.ha.time", SimpleNamespace(monotonic=lambda: clock["t"]))

    class Turns:                                                                  # the sender's pauses are what moves the time
        def is_set(self): return False

        def wait(self, pause):
            for _ in range(max(1, round(pause * FPS))):          # the lights' loop looks ahead a little with every frame
                clock["t"] += pause / max(1, round(pause * FPS))
                one.look(at)
            return clock["t"] > seconds
    one._allowed, one._over = ALL, Turns()
    one._post = lambda service, body: sent.append((clock["t"], body))
    one._send()
    return sent


def test_the_strips_get_a_drop_early_and_stay_free_for_it(rig, monkeypatch):
    blue, red, dim = (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 0.2, 1.0)
    for late in range(12):                                                        # the look ahead falls anywhere around the drop
        drop = 6.0 + late * 0.02
        at, clock = future(rig, [(-19, blue, 0.6), (4.5, dim, 0.7), (drop, red, 1.0)])      # a small change just before the drop
        clock["t"] = -8.0
        sent = [(t, b) for t, b in orders_in_show_time(monkeypatch, rig, at, clock, 12.0) if b["entity_id"] == "light.przyklad_podloga"]
        first, *rest = sent
        assert first[0] < -7.5 and first[1]["hs_color"] == [240, 100]
        assert len(rest) == 1 and rest[0][1]["hs_color"] == [0, 100] and rest[0][1]["brightness_pct"] == 100      # the small one was let go
        assert 0.3 < drop - rest[0][0] <= 0.62                                     # an order takes 0.5-0.9 s to be seen


def test_a_pulse_on_the_beat_is_not_a_change(ha, fake, rig):
    one, clock = ha(), {"t": 0.0}

    def at(s):
        return frame(rig, (1.0, 0.0, 0.0), 1.0 if (clock["t"] + s) % 0.5 < 0.25 else 0.2), 0.5
    one.ahead(at)
    one.start()
    assert until(lambda: len(fake.colours()) == len(ALL))
    run_show(one, at, clock, 12.0)
    assert len(fake.colours()) <= len(ALL) + 1


def test_the_program_looks_ahead_only_in_a_playing_show(rig):
    live, seen = Live(load_show(MOVE), rig, rig.cal, code="1234"), []
    live.ha = type("Spy", (), {"see": lambda self, s, n, own: None, "look": lambda self, f: seen.append(f and [f(s)[1] for s in (0.6, 6.6)])})()
    live.frames(1.0)
    assert seen == [None]
    live.transport.set(30.0, True, 1.0)
    for n in range(40):
        live.frames(2.0 + n / 40)
    assert len(seen) == 41 and seen[-1][0] == pytest.approx(live.show.grid.seconds_per_bar / 4)


def test_clicks_do_not_wait_but_keep_the_clouds_limit(ha, fake, rig):
    one = ha(clicks=True, pace=1.0)
    one.start()
    assert until(lambda: one.active)
    dark, clock = (0.0, 0.0, 0.0), [0.0]

    def orders():
        return [order for _, order in fake.colours("light.przyklad_ekran")]

    def show(rgb, what, seconds=2.0):                                   # called every frame, as the page does
        def step():
            clock[0] += 0.05
            one.see({}, clock[0], {k: dark for k in ("listwa_d", "listwa_b", "podloga")} | {"monitor": rgb})
            return what()
        return until(step, seconds)
    assert show((0.7, 0, 0), lambda: orders() and orders()[-1].get("rgb_color") == [255, 0, 0])
    assert show((0, 0, 0.7), lambda: orders()[-1].get("rgb_color") == [0, 0, 255])      # not after six seconds
    one.effects = {"monitor": "Party"}
    assert until(lambda: orders()[-1] == {"entity_id": "light.przyklad_ekran", "effect": "Party"}, 1.0)
    one.effects = {"monitor": "mu:Rhythm"}
    assert until(lambda: any(name == "select/select_option" and body == {"entity_id": "select.przyklad_ekran_music_mode", "option": "Rhythm"}
                             for _, name, body, *_ in fake.calls), 1.0)
    one.effects = {}
    assert show((0, 0, 0.7), lambda: "rgb_color" in orders()[-1])
    for k in range(12):
        show((0.7, 0, 0) if k % 2 else (0, 0.7, 0), lambda: False, 0.4)
    assert len(orders()) == 7                                             # nine a minute: the first was two, the music mode one


def test_an_answer_cut_in_half_is_only_a_missed_signal(ha, fake, rig, monkeypatch):
    from http.client import IncompleteRead
    one = ha()
    one.start()
    assert until(lambda: one.active)
    real, cut = HaLights._post, []

    def post(self, service, body, timeout=None):
        if len(cut) < 6:
            cut.append(service)
            raise IncompleteRead(b"")
        return real(self, service, body, timeout)
    monkeypatch.setattr(HaLights, "_post", post)
    play(one, frame(rig), 6)
    n = fake.names().count("sygnal")
    assert until(lambda: len(cut) == 6 and fake.colours() and fake.names().count("sygnal") > n)      # both threads live on
    assert one.active and {"light/turn_on", "script/pokaz_swiatel_sygnal?return_response"} <= set(cut)


@pytest.mark.parametrize("bpm", (124.0, 135.0, 140.0, 174.0))
def test_every_new_colour_reaches_the_ceiling_on_time(rig, monkeypatch, bpm):
    """A drop played through on a clock of its own: the lamps get each colour when the show has it, within the pace."""
    from lightshow import ha
    from lightshow.engine import render
    from lightshow.grid import Grid
    from lightshow.home_show import HomeShow
    from lightshow.show import Item, Show
    lights = LIGHTS
    base = {"par_colors": ["#ff0000", "#0000ff"] * 3, "head_colors": ["#ff0000"] * 4, "par_level": 1.0, "head_level": 1.0}
    show = Show({"path": "x.mp3", "style": "bigroom", "sections": [{"kind": "build", "start_bar": 1, "end_bar": 9}, {"kind": "drop", "start_bar": 9, "end_bar": 33}]},
                Grid(bpm, 0.0), [Item("auto", "palette", 1, 33, base)])
    home, beat, clock, sent = HomeShow(lights, rig), 60 / bpm, [0.0], []
    line = HaLights("", "", rig, say=lambda _: None)
    line._allowed = ["light.przyklad_sufit_1", "light.przyklad_sufit_2"]

    def moment(seconds):
        return render(show, rig, seconds), beat, home.shine(show, 1 + max(0.0, seconds) / show.grid.seconds_per_bar)

    class Over:
        def is_set(self):
            return clock[0] > 30 * show.grid.seconds_per_bar

        def wait(self, _):
            clock[0] += 0.1
            line.ahead(lambda s, now=clock[0]: moment(now + s))
            return self.is_set()

    line._over = Over()
    monkeypatch.setattr(ha, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(line, "_post", lambda _, body, timeout=None: sent.append((clock[0], body)))
    line._send()
    times = [at for at, _ in sent]
    assert min(b - a for a, b in zip(times, times[1:])) >= 3.0 - 1e-6
    drop = show.grid.seconds_at(9)
    opened = [(at, body) for at, body in sent if at > drop - 1.5]
    assert abs(opened[0][0] + ha.LEAD_S - drop) < 0.35 and opened[0][1]["brightness_pct"] > 80
    assert [body["brightness_pct"] for at, body in sent if at < drop - 1.5][-1] < 45
    hold = 2 if 8 * beat > 3.4 else 4
    steps = [at for at, _ in opened]
    assert len(steps) >= (30 - 9) // hold and all(abs(b - a - hold * 4 * beat) < 0.35 for a, b in zip(steps, steps[1:]))
