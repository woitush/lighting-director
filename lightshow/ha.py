"""LED strips and other slow lamps in the show, through Home Assistant: calm colour behind the DMX lamps, never a flash.

Home Assistant keeps the lamps' state before the show and puts it back after it. Its three scripts frame everything:
start (says which lamps may be used), a signal every 10 s (35 s of silence and it ends the show itself), stop.
Only those three scripts and the lamps below are ever called. Off unless asked for: `python -m lightshow.live --ha`.
"""

from __future__ import annotations

import colorsys
from http.client import HTTPException
import json
import os
from pathlib import Path
import threading
import time
import urllib.error
import urllib.request

from .home import FULL, HomeLights
from .settings import HOME, KEYS

# The lights of the settings file that have an `entity`, by that name.
# every_s: the least time between two orders (Govee's cloud takes 10 a minute; where nobody names a limit, 3 s is careful).
# level_in_colour: brightness goes inside the colour and is ordered only once (Govee counts it as a second order).
LAMPS = {light["entity"]: {"home": light["key"], "every_s": float(light.get("every_s", 3.0)), "pos": light["pos"], "as_one": light.get("as_one"),
                           "level_in_colour": light.get("level_in_colour") is True}
         for light in HOME["lights"] if light.get("entity")}
CLICKS = {light["entity"]: int(light["per_minute"]) for light in HOME["lights"] if light.get("entity") and light.get("per_minute")}     # orders in one minute when lamps are tried by hand
CLICKS_ELSE, CLICK_GAP_S = 30, 0.3
# A lamp that listens to the room by itself in these; choosing one switches it on, any colour ends it.
MUSIC, MUSIC_ENTITY = "mu:", next((light["music_entity"] for light in HOME["lights"] if light.get("music_entity")), None)
MUSIC_MODES = ("Rhythm", "FlowingLight", "Torch", "Windmill", "Hooray", "Sprouting", "Expansion", "Hopping")
STOP_S = 40.0                # putting the lamps back may take Home Assistant a second try after 15 s
LEAST_PCT = 5                # a dark moment dims them; switched off, they would come back late
LEAD_S = 0.6                 # order -> visible, measured (0.5-0.9 s): the order goes out this much early
BIG = 0.35                   # a change worth being exactly on time for (a drop, a break)
SETTLE_S = 1.5               # a colour that keeps changing is not waited for longer than this
SMALL = 0.1                  # a change smaller than this is not worth an order
WHY = {"brak_lamp": "żadna lampa nie jest dostępna", "blad_zapisu": "nie udało się zapamiętać stanu lamp",
       "klucz": "Home Assistant nie przyjął klucza",
       "zgaszono": "ktoś zgasił światła", "brak_sesji": "Home Assistant zakończył pokaz (np. po restarcie)"}


def load_key(path: Path) -> tuple[str, str]:
    """(address, token) from the user's file; the token never appears in a message."""
    if not Path(path).is_file():
        raise SystemExit(f"Brak pliku z kluczem do Home Assistant: {path}")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        url, token = data["url"].strip().rstrip("/"), data["token"].strip()
        if not url.startswith(("http://", "https://")) or not token:
            raise ValueError
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise SystemExit(f'Plik {path} ma mieć postać {{"url": "http://...", "token": "..."}}') from None
    return url, token


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_):          # following one would send the key to another machine
        return None


_open = urllib.request.build_opener(_Stay, urllib.request.ProxyHandler({})).open


def setup(path: Path, url: str, ask=None) -> None:
    """The user pastes the token; it is checked by reading the lamps' state (nothing changes) and saved."""
    import getpass
    token = (ask or getpass.getpass)("Wklej token z Home Assistant (nie będzie go widać) i naciśnij Enter: ").strip()
    if not token:
        raise SystemExit("Nic nie wklejono, nic nie zapisano.")
    lamps = []
    for entity in LAMPS:
        try:
            with _open(urllib.request.Request(f"{url}/api/states/{entity}", headers={"Authorization": f"Bearer {token}"}), timeout=5) as reply:
                lamps.append((entity, json.loads(reply.read()).get("state")))
        except urllib.error.HTTPError as error:
            if error.code in (401, 403):
                raise SystemExit("Home Assistant odrzucił ten token, nic nie zapisano.") from None
            lamps.append((entity, "nie znaleziono"))
        except (OSError, ValueError):                       # a header with odd characters is a ValueError too
            raise SystemExit("Nie udało się połączyć z Home Assistant, nic nie zapisano.") from None
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"url": url, "token": token}), encoding="utf-8")
    print("Token działa i jest zapisany. Lampy:")
    for entity, state in lamps:
        print(f"  {entity}: {state}")


def _look(rgb: tuple, last: tuple | None) -> tuple | None:
    """(pure colour, percent) to order; a dark moment keeps the last colour, dim; None: no colour seen yet."""
    top = max(rgb)
    if top < 0.004 and last is None:
        return None
    return tuple(v / top for v in rgb) if top >= 0.004 else last[0], max(LEAST_PCT, min(100, round(100 * top / FULL)))


def _ours(own: dict | None = None) -> dict:
    return {entity: own[lamp["home"]] for entity, lamp in LAMPS.items() if own and lamp["home"] in own}


def _apart(a: tuple, b: tuple) -> float:
    return max(*(abs(x - y) for x, y in zip(a[0], b[0])), abs(a[1] - b[1]) / 100)


class HaLights:
    rehearsal = False

    def __init__(self, url: str, token: str, rig, say=print, *, pulse_s=10.0, silence_s=30.0, retry_s=5.0,
                 settle_s=2.0, timeout_s=4.0, pace=1.0, clicks=False):
        self._url, self._token, self._say = url, token, say
        self._pulse_s, self._silence_s, self._retry_s = pulse_s, silence_s, retry_s
        self._settle_s, self._timeout_s, self._pace = settle_s, timeout_s, pace
        self._colours = HomeLights([{"key": k, "pos": lamp["pos"], "as_one": lamp.get("as_one")} for k, lamp in LAMPS.items()], rig)
        self._clicks = clicks                # lamps are tried by hand: at once, but never over a minute's limit
        self.effects: dict[str, str] = {}    # home lamp's key -> an effect of its own ("mu:": a music mode) instead of a colour
        self.keep = None                     # afterwards.Keep: a sudden end is made good by its helper
        self.shown: dict[str, tuple] = {}    # home lamp's key -> what it really has now, for the preview
        self._ordered: dict[str, float] = {}
        self._now: dict[str, tuple] = {}
        self._blackout = False
        self._plan = None                    # the moments `look` has yet to work out
        self._known: dict[float, dict] | None = None      # seconds from "soon" -> colours by lamp; None: nobody knows
        self._allowed: list[str] = []
        self.joining, self.why = True, ""    # for the page: not begun yet; why it is not in the show
        self._session = False                # Home Assistant holds the lamps' state for us
        self._quit = threading.Event()       # the program is closing
        self._over = threading.Event()       # no more colours, whatever the reason
        self._threads: list[threading.Thread] = []

    @property
    def active(self) -> bool:
        return self._session and not self._over.is_set()

    # ---- the show's side: called 40 times a second, never waits -------------------------------------------
    def see(self, state: dict, now: float, own: dict | None = None) -> None:
        """`own`: what the home lamps' own part of the show gives them (home_show.py), by their keys."""
        self._now = _ours(own) if self._clicks else self._colours.step(state, now, own=_ours(own))

    def blackout(self, on: bool) -> None:
        self._blackout = on

    def ahead(self, frame) -> None:
        """frame(s) -> (lamps' states, seconds per beat, the home lamps' own part) s seconds from now; None: not known."""
        self._plan = None
        while True:
            self.look(frame)
            if self._plan is None:
                return

    def look(self, frame, most: int = 2) -> None:
        """The same a few moments at a time, for the lights' loop: no frame waits until all of them are worked out."""
        if frame is None:
            self._known = self._plan = None
            return
        if self._plan is None:
            beat = frame(LEAD_S)[1]
            offsets = sorted({0.0, beat, *(lamp["every_s"] for lamp in LAMPS.values())}, reverse=True)      # "soon" last: the freshest
            self._plan = beat, [(o, k) for o in offsets for k in range(4)], {o: [] for o in offsets}, False
            return
        beat, todo, seen, dark = self._plan
        for offset, k in todo[:most]:                # over one beat: a pulse on the beat is not a change of colour
            state, _, *own = frame(LEAD_S + offset + k * beat / 4)
            if offset == 0.0 and k == 0:
                dark = len(own) == 2 and own[1] is True
            seen[offset].append(self._colours.target(state, _ours(own[0] if own else None)))
        del todo[:most]
        if todo:
            return
        known = {"beat": beat, "blackout": dark}
        for offset, moments in seen.items():
            known[offset] = {}
            for key in LAMPS:
                got = [s[key] for s in moments if s[key] is not None]
                if got:
                    known[offset][key] = tuple(sum(v) / len(got) for v in zip(*got))
        self._known, self._plan = known, None

    # ---- Home Assistant's side ----------------------------------------------------------------------------
    def _post(self, service: str, body: dict, timeout: float | None = None):
        request = urllib.request.Request(f"{self._url}/api/services/{service}", json.dumps(body).encode(), method="POST",
                                         headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"})
        with _open(request, timeout=timeout or self._timeout_s) as reply:
            return json.loads(reply.read() or b"null")

    def _script(self, name: str) -> dict | None:
        """What the script answered; {} when it said nothing usable; None: no connection."""
        try:
            answer = self._post(f"script/{HOME['scripts']}_{name}?return_response", {}, STOP_S if name == "stop" else None)
        except ValueError:
            return {}
        except urllib.error.HTTPError as error:
            return {"powod": "klucz"} if error.code in (401, 403) else None
        except (OSError, HTTPException):     # the second one: an answer cut in half
            return None
        said = answer.get("service_response") if isinstance(answer, dict) else None
        return said if isinstance(said, dict) else {}

    def _read(self) -> None:
        """What the lamps have by Home Assistant's account (reading only); a lamp ordered a moment ago is left out."""
        for entity, lamp in LAMPS.items():
            if time.monotonic() - self._ordered.get(entity, -1e9) < 3.0:
                continue
            request = urllib.request.Request(f"{self._url}/api/states/{entity}", headers={"Authorization": f"Bearer {self._token}"})
            try:
                with _open(request, timeout=self._timeout_s) as reply:
                    state = json.loads(reply.read())
                about = state.get("attributes") or {}
                if state["state"] == "off":
                    self.shown[lamp["home"]] = (0.0, 0.0, 0.0)
                elif about.get("rgb_color"):
                    level = FULL * (about.get("brightness") or 255) / 255
                    self.shown[lamp["home"]] = tuple(level * v / 255 for v in about["rgb_color"])
            except (OSError, HTTPException, ValueError, KeyError, TypeError, AttributeError):
                pass

    def start(self) -> None:
        self._threads = [threading.Thread(target=self._run, daemon=True, name="ha")]
        self._threads[0].start()

    def _run(self) -> None:
        self._read()
        if self.keep is not None:
            self.keep.left("Listwy", STOP_S, self._quit)      # the last show may still be on its way out: its "stop" must not end this one
        begun = self._begin()
        self.joining = False
        if not begun:
            return
        sender = threading.Thread(target=self._send, daemon=True, name="ha-kolory")
        self._threads.append(sender)
        sender.start()
        heard = time.monotonic()
        while not self._over.wait(self._pulse_s):
            answer = self._script("sygnal")
            if answer is not None and answer.get("trwa") is True:
                heard = time.monotonic()
                self._refresh_allowed(answer.get("encje"))
                self._read()
            elif answer:                                                    # it says the show is over
                return self._end(WHY.get(answer.get("powod"), "Home Assistant zakończył pokaz"))
            elif time.monotonic() - heard > self._silence_s:                # by now it is ending the show itself
                return self._end("Home Assistant nie odpowiada")

    def _begin(self) -> bool:
        cleaned = False
        while not self._quit.is_set():
            answer = self._script("start")
            if answer is None:
                self.why = "brak połączenia z Home Assistant"
                self._say("Lampy z Home Assistant: brak połączenia, pokaz gra bez nich.")
                return False
            if answer.get("gotowe") is True:
                self._refresh_allowed(answer.get("encje", []))
                if self.keep is not None:
                    self.keep.put("Listwy", True)
                self._session = True
                self._say(f"Lampy z Home Assistant: {len(self._allowed)} w pokazie.")
                return True
            why = answer.get("powod")
            if why == "zajete":                                            # something else at home is using them for a moment
                self._quit.wait(self._retry_s)
            elif why == "juz_trwa" and not cleaned:                         # left behind by a crash
                cleaned = True
                self._script("stop")
            else:
                self.why = WHY.get(why, "Home Assistant odmówił")
                self._say(f"Lampy z Home Assistant: {self.why}, pokaz gra bez nich.")
                return False
        return False

    def _refresh_allowed(self, reported) -> None:
        # Older heartbeat scripts omit this field. Only HA may add a lamp whose previous state it saved.
        if not isinstance(reported, list):
            return
        allowed = [entity for entity in LAMPS if entity in reported]
        for entity in self._allowed:
            if entity not in allowed:
                self.shown[LAMPS[entity]["home"]] = (0.0, 0.0, 0.0)
        self._allowed = allowed

    def _units(self, allowed: list[str]) -> list[tuple]:
        units = []
        for entity in allowed:
            group = LAMPS[entity].get("as_one")
            unit = ((entity,) if self._clicks or not group else
                    tuple(key for key in allowed if LAMPS[key].get("as_one") == group))
            if unit not in units:
                units.append(unit)
        return units

    def _settled(self, entity: str, last: tuple | None) -> bool:
        """Nothing new to order just now, or only something small that is let go because a drop is coming."""
        known = self._known
        if known is None or last is None or entity not in known[0.0]:
            return False
        look = _look(known[0.0][entity], last)
        if look is None or _apart(look, last) < SMALL:
            return True
        soon = known[LAMPS[entity]["every_s"]].get(entity, known[0.0][entity])
        return _apart(look, last) < BIG <= _apart(_look(soon, look), look)

    def _wanted(self, entity: str, last: tuple | None, waiting: float) -> tuple | None:
        """What to order now, or None: nothing new, or better a moment later."""
        known, every = self._known, LAMPS[entity]["every_s"]
        if known is None or entity not in known[0.0]:
            if entity not in self._now:
                return None
            look = _look(self._now[entity], last)
            return look if look and (last is None or _apart(look, last) >= SMALL) else None
        look = _look(known[0.0][entity], last)
        if look is None or last is None:
            return look
        change = _apart(look, last)
        if change < SMALL and not (look[1] == LEAST_PCT != last[1]):
            return None

        def later(offset):
            return _apart(_look(known[offset].get(entity, known[0.0][entity]), look), look)
        if later(known["beat"]) >= (SMALL if change >= BIG else BIG) and waiting < SETTLE_S:
            return None                                                     # in the middle of a change: a beat later it is whole
        if change < BIG and later(every) >= BIG:
            return None                                                     # a drop is coming: stay free for it
        return look

    def _send(self) -> None:
        sent: dict[str, tuple] = {}
        at, since = {k: -1e9 for k in LAMPS}, {}
        orders: dict[str, list] = {k: [] for k in LAMPS}
        allowed, units = [], []
        bright: set[str] = set()             # level_in_colour lamps that stand at full brightness already
        while not self._over.wait(0.02):
            current = self._allowed
            if current != allowed:
                allowed, previous = current, units
                units = self._units(allowed)
                for unit in units:
                    if unit not in previous:
                        # The returning strip must receive today's colour, even if its other half had no change.
                        sent.pop(unit[0], None)
                        since.pop(unit[0], None)
            for unit in units:
                entity = unit[0]
                if self._over.is_set():
                    return
                now = time.monotonic()
                orders[entity] = [t for t in orders[entity] if now - t < 60]
                if self._clicks:
                    wait = now - at[entity] < CLICK_GAP_S or len(orders[entity]) >= CLICKS.get(entity, CLICKS_ELSE)
                else:
                    wait = now - max(at[key] for key in unit) < LAMPS[entity]["every_s"] * self._pace
                if wait:
                    since.pop(entity, None)
                    continue
                target = list(unit) if len(unit) > 1 else entity
                if self._blackout or (self._known or {}).get("blackout"):
                    if sent.get(entity) != "blackout":
                        for key in unit:
                            at[key] = now
                        try:
                            self._post("light/turn_off", {"entity_id": target})
                            sent[entity] = "blackout"
                            for key in unit:
                                self.shown[LAMPS[key]["home"]] = (0.0, 0.0, 0.0)
                                self._ordered[key] = time.monotonic()
                        except (OSError, HTTPException, ValueError):
                            pass
                    continue
                if effect := self.effects.get(LAMPS[entity]["home"]):
                    if sent.get(entity) != effect:
                        at[entity] = now
                        orders[entity].append(now)
                        try:
                            if effect.startswith(MUSIC):
                                self._post("select/select_option", {"entity_id": MUSIC_ENTITY, "option": effect[len(MUSIC):]})
                            else:
                                self._post("light/turn_on", {"entity_id": entity, "effect": effect})
                            sent[entity] = effect
                        except (OSError, HTTPException, ValueError):
                            pass
                    continue
                if isinstance(sent.get(entity), str):
                    del sent[entity]                                        # after an effect any colour is new
                if self._settled(entity, sent.get(entity)):
                    since.pop(entity, None)                                 # the wait for a whole change starts with the change
                look = self._wanted(entity, sent.get(entity), now - since.setdefault(entity, now))
                if look is None:
                    continue
                pure, pct = look
                if LAMPS[entity]["level_in_colour"]:
                    # Govee counts colour and brightness as two orders, so brightness is sent only once.
                    colour = {"rgb_color": [round(255 * v * pct / 100) for v in pure]} | ({} if entity in bright else {"brightness_pct": 100})
                else:
                    h, s, _ = colorsys.rgb_to_hsv(*pure)
                    colour = {"hs_color": [round(360 * h) % 360, round(100 * s)], "brightness_pct": pct}
                two = LAMPS[entity]["level_in_colour"] and entity not in bright
                orders[entity] += [now] * (2 if two else 1)
                for key in unit:
                    at[key] = now + (LAMPS[entity]["every_s"] * self._pace if two and not self._clicks else 0)
                # a failed order counts too: limits first
                try:
                    self._post("light/turn_on", {"entity_id": target, **colour})
                    sent[entity] = look
                    arrived = time.monotonic()
                    for one in unit:
                        self.shown[LAMPS[one]["home"]] = tuple(FULL * pct / 100 * v for v in pure)
                        self._ordered[one] = arrived
                    if two:
                        bright.add(entity)
                except (OSError, HTTPException, ValueError):
                    pass                                                    # the next one will be newer anyway

    def _end(self, why: str | None = None) -> None:
        """Let go of the lamps: no more colours, then Home Assistant puts back what it remembered."""
        self._over.set()
        self.joining, self.why = False, why or self.why
        for thread in self._threads[1:]:
            thread.join(self._timeout_s + 1)
        if self._session:
            self._session = False
            time.sleep(self._settle_s)                                      # orders still on their way
            if self._stopped(self._script("stop")) and self.keep is not None:
                self.keep.drop("Listwy", os.getpid())
            self._read()
        if why:
            self._say(f"Lampy z Home Assistant: {why}, pokaz gra dalej bez nich.")

    @classmethod
    def stop_only(cls, url: str, token: str) -> None:
        """For the helper after a sudden end: Home Assistant puts back what it remembered."""
        one = cls.__new__(cls)
        one._url, one._token, one._timeout_s = url, token, 10.0
        if not cls._stopped(one._script("stop")):
            raise OSError("Home Assistant nie potwierdził końca pokazu")

    @staticmethod
    def _stopped(answer: dict | None) -> bool:
        """Home Assistant ended the show, or there was none; an empty answer: another "stop" is finishing the job."""
        return answer is not None and (not answer or answer.get("zakonczono") is True or answer.get("powod") == "brak_sesji")

    def close(self) -> None:
        self._quit.set()
        self._over.set()
        if self._threads:
            self._threads[0].join(3 * self._timeout_s + self._settle_s + 3)
        self._end()


class Rehearsal(HaLights):
    """The strips without the strips: the same decisions at the same pace, so that the simulator alone tells the truth too."""
    rehearsal = True

    def __init__(self, rig, *, lead_s: float = LEAD_S, pace: float = 1.0):
        super().__init__("", "", rig, say=lambda _: None, settle_s=0.0, pace=pace)
        self._lead_s = lead_s

    def _read(self) -> None: ...

    def _script(self, name: str) -> dict:
        return {"gotowe": True, "encje": list(LAMPS), "trwa": True}

    def _post(self, service: str, body: dict, timeout=None) -> None:
        self._over.wait(self._lead_s)


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("Podaj adres Home Assistanta, na przykład:  python -m lightshow.ha http://homeassistant.local:8123")
    setup(KEYS / "ha.json", sys.argv[1].rstrip("/"))
