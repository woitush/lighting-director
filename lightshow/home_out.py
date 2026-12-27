"""Hue, Hexa and Glide in the show: the colours home.py works out, sent to the real lamps.

Off unless asked for: `hue` or `govee` switched on in the settings and a start with the lamps. What the lamps showed before is kept and
put back at the end. Each kind of lamp has its own thread; a lamp that does not answer is left out and never holds the
show up. The other rooms' lamps are never touched: only the spots, and the bridge's zone, named here.
"""

from __future__ import annotations

from http.client import HTTPException
import json
import os
import threading
import time

from .govee import Govee
from .hue_stream import HueStream
from .settings import HOME

ZONE = HOME["hue_zone"]              # the bridge's Entertainment zone with the spots of the room
HUE_FPS, GOVEE_FPS = 25, 10
PIECES_S = 20.0                      # Govee: colours piece by piece are asked for again this often
AGAIN_S = 2.0                        # Govee: the same colour is repeated this often (packets can get lost)
RETRY_S = 5.0
TROUBLE = (OSError, ValueError, KeyError, HTTPException)      # the last one: an answer cut in half


class _Lamps:
    """One kind of lamp: open, send while the show runs, put back. Subclasses do the talking."""
    name, fps = "", 1

    def __init__(self, lamps: list[dict], say=print):
        self.lamps, self.say = lamps, say
        self.now: dict[str, tuple] = {}
        self.shown: dict[str, tuple] = {}         # what went out last, for the preview; a lamp that is not reached is not in it
        self.working, self.joining = False, True  # joining: the first try is not over yet
        self.keep = None                          # afterwards.Keep: what they showed before, safe from a sudden end
        self._quit = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name=self.name)

    def start(self) -> None:
        self._thread.start()

    def close(self, wait: float = 12.0) -> None:
        self._quit.set()
        if self._thread.ident:
            self._thread.join(wait)

    def _run(self) -> None:
        told = False
        try:
            while not self._quit.is_set():
                try:
                    if self.keep is not None and not self.was:
                        self.was = self.keep.left(self.name, quit=self._quit) or {}      # a run that was cut off: not its last colours
                        if self._quit.is_set():
                            self.was = {}                 # closed again already: they stay the last run's to give back
                            break
                        self.note()                       # from now on they are this run's to give back, reached or not
                    self.open()
                    self.working, self.joining, told = True, False, False
                    self.say(f"{self.name}: gra w pokazie.")
                    while not self._quit.wait(1 / self.fps):
                        now = self.now
                        self.send(now)
                        self.shown = {key: now.get(key, (0.0, 0.0, 0.0)) for key in self.reached()}
                except TROUBLE as error:
                    self.working, self.joining, self.shown = False, False, {}
                    if not told:
                        told = True
                        self.say(f"{self.name}: nie działa ({error}), pokaz gra dalej, próbuję co {RETRY_S:.0f} s.")
                    self.pause()
                    self._quit.wait(RETRY_S)
        finally:
            self.working = False
            try:
                self.end()
                if self.keep is not None:
                    self.keep.drop(self.name, os.getpid())
            except TROUBLE as error:
                self.say(f"{self.name}: nie udało się przywrócić świateł ({error}).")
                if self.keep is not None:
                    self.keep.drop(self.name, os.getpid(), self.was)

    def note(self) -> None:
        """Before the first change: what they show goes into the file."""
        if self.keep is not None and self.was:
            self.keep.put(self.name, self.was)

    def back(self, was: dict) -> None:
        """Only put back what was noted, without playing."""
        self.was = was
        self.end()

    def reached(self) -> list[str]:
        return [lamp["key"] for lamp in self.lamps]

    def open(self) -> None: ...
    def send(self, colours: dict[str, tuple]) -> None: ...
    def pause(self) -> None: ...
    def end(self) -> None: ...                    # OSError when some did not go back; `was` is then what is left to do


class HueSpots(_Lamps):
    name, fps = "Spoty Hue", HUE_FPS

    def __init__(self, lamps, key: dict, say=print, stream=HueStream):
        super().__init__(lamps, say)
        self.key, self._stream, self._line = key, stream, None
        self.was: dict[str, dict] = {}            # light id -> what it showed before
        self.channels: dict[int, str] = {}        # channel -> our lamp's key

    def _get(self, what: str) -> list[dict]:
        with self._stream(self.key, "")._ask("GET", f"/clip/v2/resource/{what}") as reply:
            return json.loads(reply.read())["data"]

    def open(self) -> None:
        zones = self._get("entertainment_configuration")
        zone = next((z for z in zones if z["metadata"]["name"] == ZONE), None)
        if zone is None:
            raise ValueError(f"na mostku nie ma strefy „{ZONE}”")
        if any(z["status"] != "inactive" for z in zones):
            raise ValueError("ktoś inny używa trybu muzycznego mostka")
        ours = {lamp["name"]: lamp["key"] for lamp in self.lamps}
        lights = {l["owner"]["rid"]: l for l in self._get("light") if l["metadata"]["name"] in ours}      # by device
        device = {e["id"]: e["owner"]["rid"] for e in self._get("entertainment")}
        self.channels, mine = {}, set()
        for channel in zone["channels"]:
            light = lights.get(device.get(channel["members"][0]["service"]["rid"]))
            if light is None:
                raise ValueError("w strefie jest lampa, której nie ma w ustawieniach")
            self.channels[channel["channel_id"]] = ours[light["metadata"]["name"]]
            mine.add(light["id"])                 # only the zone's: another room may have a lamp of the same name
        self.was = {l["id"]: _shows(l) for l in lights.values() if l["id"] in mine} | self.was
        self.note()
        self._line = self._stream(self.key, zone["id"]).__enter__()

    def reached(self) -> list[str]:
        return list(self.channels.values())

    def send(self, colours) -> None:
        self._line.send({channel: colours.get(key, (0.0, 0.0, 0.0)) for channel, key in self.channels.items()})

    def pause(self) -> None:
        line, self._line = self._line, None
        if line is not None:
            try:
                line.__exit__(None, None, None)
            except TROUBLE:
                pass

    def back(self, was: dict) -> None:
        """A program that was cut off left the zone in the fast mode, where plain orders may not count; the program itself ends it first too."""
        try:
            for zone in self._get("entertainment_configuration"):
                if zone["metadata"]["name"] == ZONE and zone["status"] != "inactive":
                    self._stream(self.key, "")._ask("PUT", f"/clip/v2/resource/entertainment_configuration/{zone['id']}", {"action": "stop"}).close()
        except TROUBLE:
            pass                                  # it ends by itself after a few seconds
        super().back(was)

    def end(self) -> None:
        self.pause()
        failed: dict[str, Exception] = {}
        for light, was in self.was.items():
            try:
                self._restore(light, was, 1 if failed else 3)      # a bridge that is gone: do not wait for it again and again
            except TROUBLE as error:
                failed[light] = error
        if failed:
            self.was = {light: self.was[light] for light in failed}
            raise OSError(f"{next(iter(failed.values()))}")

    def _restore(self, light: str, was: dict, tries: int) -> None:
        order = {"on": {"on": True}, "dimming": {"brightness": max(1.0, was["brightness"])}, **was["colour"]}
        for body in (order, *([] if was["on"] else [{"on": {"on": False}}])):
            for attempt in range(tries):
                try:
                    self._stream(self.key, "")._ask("PUT", f"/clip/v2/resource/light/{light}", body).close()
                    break
                except (OSError, HTTPException):
                    if attempt == tries - 1:
                        raise
                    time.sleep(0.2)


def _shows(light: dict) -> dict:
    white = light.get("color_temperature", {})
    warm = white.get("mirek_valid") and white.get("mirek")
    return {"on": light["on"]["on"], "brightness": light["dimming"]["brightness"],
            "colour": {"color_temperature": {"mirek": white["mirek"]}} if warm else {"color": {"xy": light["color"]["xy"]}}}


class GoveeWalls(_Lamps):
    name, fps = "Hexa i Glide", GOVEE_FPS

    def __init__(self, lamps, say=print, connect=Govee):
        super().__init__(lamps, say)
        self._connect, self._line = connect, None
        self.was: dict[str, dict] = {}            # address -> what it showed before
        self.at: dict[str, str] = {}              # our lamp's key -> address
        self._sent: dict[str, tuple] = {}
        self._pieces: dict[str, float] = {}       # address -> when it was last told to take colours piece by piece

    def open(self) -> None:
        self._line = self._line or self._connect()
        found = self._line.find({lamp["govee"] for lamp in self.lamps})
        self.at = {}
        for lamp in self.lamps:
            address = found.get(lamp["govee"])
            if address and address not in self.was:
                was = self._line.status(address)
                if was is None:                   # without knowing it, it could not be put back
                    continue
                self.was[address] = was
            if address:
                self.at[lamp["key"]] = address
        if not self.at:
            raise ValueError("lampy nie odpowiadają")
        self.note()
        for address in self.at.values():
            self._line.turn(address, True)
            self._line.brightness(address, 100)
        if missing := [lamp["name"] for lamp in self.lamps if lamp["key"] not in self.at]:
            self.say(f"{self.name}: bez {', '.join(missing)} (nie odpowiada).")
        self._sent = {}

    def reached(self) -> list[str]:
        return list(self.at)

    def send(self, colours) -> None:
        now = time.monotonic()
        for key, address in self.at.items():
            if isinstance(wanted := colours.get(key), list):       # a colour for every piece of the lamp
                if now - self._pieces.get(address, -1e9) > PIECES_S:
                    self._line.pieces(address, True)
                    self._pieces[address] = now
                self._line.piece_colours(address, [tuple(round(255 * min(1.0, max(0.0, v))) for v in c) for c in wanted])
                self._sent.pop(key, None)
                continue
            if self._pieces.pop(address, None) is not None:
                self._line.pieces(address, False)
            rgb = tuple(round(255 * min(1.0, max(0.0, v))) for v in colours.get(key, (0.0, 0.0, 0.0)))
            last = self._sent.get(key)
            if last and now - last[1] < AGAIN_S and max(abs(a - b) for a, b in zip(rgb, last[0])) < 4:
                continue
            self._line.colour(address, rgb)
            self._sent[key] = (rgb, now)

    def end(self) -> None:
        if self._line is None:
            if not self.was:
                return
            self._line = self._connect()          # noted by a run that was cut off, and not reached in this one
        try:
            for address in self._pieces:
                self._line.pieces(address, False)
            failed: dict = {}

            def restore(address, was):
                try:
                    self._line.restore(address, was)
                except Exception as error:             # noqa: BLE001 — told below, after the other lamp had its turn
                    failed[address] = error
            threads = [threading.Thread(target=restore, args=item) for item in self.was.items()]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            for address, was in self.was.items():      # an order gets no answer: only a question shows that the lamp was there to hear it
                if address not in failed:
                    state = self._line.status(address)
                    if state is None or bool(state["onOff"]) != bool(was["onOff"]):
                        failed[address] = OSError("nie odpowiada" if state is None else "nie posłuchała")
            if failed:
                self.was = {address: self.was[address] for address in failed}
                raise OSError(f"{next(iter(failed.values()))}")
        finally:
            self._line.close()


class HomeOut:
    """All of them together; `see` is called with every frame and never waits."""

    def __init__(self, parts: list[_Lamps]):
        self.parts = parts

    @classmethod
    def make(cls, lamps: list[dict], hue_key: dict | None, say=print) -> "HomeOut":
        spots, walls = [l for l in lamps if l["kind"] == "spot"], [l for l in lamps if l.get("govee")]
        return cls([*([HueSpots(spots, hue_key, say)] if spots and hue_key else []), *([GoveeWalls(walls, say)] if walls else [])])

    def see(self, colours: dict[str, tuple]) -> None:
        for part in self.parts:
            part.now = dict(colours)

    def start(self) -> None:
        for part in self.parts:
            part.start()

    def close(self) -> None:
        for part in self.parts:
            part._quit.set()
        for part in self.parts:
            part.close()
