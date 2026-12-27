"""Govee wall lamps straight over the home network (their LAN API): find them, ask what they show, set a colour.

They tell their state only to someone who has just asked "who is there?" (scan) on the same connection, and a colour
switches a dark lamp on: both measured on a Hexa and a Glide.
"""

from __future__ import annotations

import base64
import ipaddress
import json
import socket
import threading
import time

from .settings import HOME

ASK, HEAR, TALK, GROUP = 4001, 4002, 4003, "239.255.255.250"
MET_S = 5.0            # so long after the last "who is there?" it is asked again before a question


def home_address() -> str:
    """This computer's address at home; asked by name, because a VPN may own the default route."""
    if HOME["my_address"]:
        return HOME["my_address"]
    mine = [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if ip.startswith("192.168.")] \
        or [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2] if ip.startswith("10.") or ipaddress.ip_address(ip) in ipaddress.ip_network("172.16.0.0/12")]
    if not mine:
        raise OSError("ten komputer nie jest w sieci domowej")
    return mine[0]


def _same(a: dict, b: dict) -> bool:
    return bool(a["onOff"]) == bool(b["onOff"]) and abs(a["brightness"] - b["brightness"]) <= 2 \
        and a.get("colorTemInKelvin", 0) == b.get("colorTemInKelvin", 0) and all(abs(a["color"][c] - b["color"][c]) <= 3 for c in "rgb")


class Govee:
    def __init__(self, me: str | None = None, *, ask=(GROUP, ASK), hear: int = HEAR, talk: int = TALK):
        self._ask, self._talk = ask, talk
        self._ear = threading.Lock()                          # two lamps may be asked at once: whoever listens files the other's answer too
        self._heard: dict[tuple, tuple] = {}                  # (what, address) -> (when, answer)
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            me = me or home_address()
            self._socket.bind((me, hear))
            self._socket.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(me))
        except OSError:
            self._socket.close()
            raise

    def _send(self, to: tuple, cmd: str, data: dict) -> None:
        self._socket.sendto(json.dumps({"msg": {"cmd": cmd, "data": data}}).encode(), to)

    def _hear(self, cmd: str, until: float):
        while (left := until - time.monotonic()) > 0:
            self._socket.settimeout(left)
            try:
                raw, who = self._socket.recvfrom(4096)
                message = json.loads(raw)["msg"]
                if message["cmd"] == cmd:
                    return message["data"], who[0]
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return None

    def find(self, models: set[str], tries: int = 4, wait: float = 1.0) -> dict[str, str]:
        """model -> address of those that answer."""
        found: dict[str, str] = {}
        for _ in range(tries):
            self._send(self._ask, "scan", {"account_topic": "reserve"})
            until = time.monotonic() + wait
            while set(found) != models and (got := self._hear("scan", until)):
                if got[0].get("sku") in models:
                    found[got[0]["sku"]] = got[1]
            if set(found) == models:
                break
        return found

    def _answer(self, cmd: str, address: str, since: float, wait: float) -> dict | None:
        until = time.monotonic() + wait
        while True:
            with self._ear:
                when, answer = self._heard.get((cmd, address), (-1e9, None))
                if when >= since:
                    return answer
                if time.monotonic() >= until:
                    return None
                self._socket.settimeout(0.05)
                try:
                    raw, who = self._socket.recvfrom(4096)
                    message = json.loads(raw)["msg"]
                    self._heard[message["cmd"], who[0]] = time.monotonic(), message["data"]
                except (OSError, ValueError, KeyError, TypeError):
                    continue

    def status(self, address: str, tries: int = 4, wait: float = 0.6) -> dict | None:
        for _ in range(tries):
            asked = time.monotonic()
            if asked - self._heard.get(("scan", address), (-1e9,))[0] > MET_S:
                self._send(self._ask, "scan", {"account_topic": "reserve"})
                self._answer("scan", address, asked, wait / 2)
            asked = time.monotonic()
            self._send((address, self._talk), "devStatus", {})
            if (got := self._answer("devStatus", address, asked, wait)) is not None:
                return got
        return None

    def colour(self, address: str, rgb, kelvin: int = 0) -> None:
        self._send((address, self._talk), "colorwc", {"color": dict(zip("rgb", rgb)), "colorTemInKelvin": kelvin})

    def brightness(self, address: str, pct: int) -> None:
        self._send((address, self._talk), "brightness", {"value": pct})

    def turn(self, address: str, on: bool) -> None:
        self._send((address, self._talk), "turn", {"value": int(on)})

    def _packed(self, address: str, *data: int) -> None:
        """The way desktop programs colour a lamp piece by piece: BB, length, data, everything xor-ed."""
        packet = bytes([0xBB, (len(data) - 1) >> 8, (len(data) - 1) & 255, *data])
        check = 0
        for byte in packet:
            check ^= byte
        self._send((address, self._talk), "razer", {"pt": base64.b64encode(packet + bytes([check])).decode()})

    def pieces(self, address: str, on: bool) -> None:
        """Colours piece by piece, on or off; by itself the lamp leaves this after a minute."""
        self._packed(address, 0xB1, int(on))

    def piece_colours(self, address: str, colours) -> None:
        self._packed(address, 0xB0, 1, len(colours), *(v for rgb in colours for v in rgb))

    def restore(self, address: str, was: dict) -> None:
        """What it showed before, without a blink: a lamp that is dark and should be is left alone, colour or not."""
        def paint():
            self.colour(address, [was["color"][c] for c in "rgb"], was.get("colorTemInKelvin", 0))
            time.sleep(0.1)
            self.brightness(address, was["brightness"])
            time.sleep(0.1)
        for _ in range(4):                                    # a lost packet must not leave it changed
            state = self.status(address, tries=2)
            if state is None:
                break
            if not was["onOff"] and not state["onOff"] or _same(state, was):
                return
            if _same(state | {"onOff": was["onOff"]}, was):   # only the switch is left
                self.turn(address, bool(was["onOff"]))
                time.sleep(0.1)
            else:
                paint()
        for _ in range(3):                                    # nobody answers, or it never says what was asked for
            if was["onOff"]:
                paint()
            else:                                             # never a colour here: it would light a dark lamp up
                self.turn(address, False)
                time.sleep(0.1)

    def close(self) -> None:
        self._socket.close()
