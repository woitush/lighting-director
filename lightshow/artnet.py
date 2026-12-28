"""The stage over the home network: DMX frames as Art-Net packets, for any Art-Net node.

    with ArtNet("192.168.1.50") as lamps:      # the node's own address; opening sends one dark frame
        lamps.send(frame)                      # 512 values, about 40 times a second; leaving sends darkness again

Art-Net™ Designed by and Copyright Artistic Licence.
The packet follows `lighting/dmx.py` of dj-lights, https://github.com/gatordevin/dj-lights, Copyright (c) 2026 Devin Willis,
MIT License (LICENSES/MIT-dj-lights.txt).

Only to the one address written in the settings, never to the whole network. A node does not answer: "sent" is all that
can be known here, not "lit".
"""

from __future__ import annotations

import ipaddress
import socket
import struct
import time

PORT = 6454
DARK = bytes(512)


def address(text: str) -> str:
    """The node's address, checked: one device, not everybody."""
    try:
        there = ipaddress.IPv4Address(str(text))
    except ValueError:
        raise ValueError(f"„{text}” to nie jest adres w rodzaju 192.168.1.50") from None
    if there.is_multicast or there.is_unspecified or there == ipaddress.IPv4Address("255.255.255.255") or str(there).endswith(".255"):
        raise ValueError(f"{there} to adres całej sieci: wpisz adres samego urządzenia Art-Net")
    return str(there)


def packet(frame: bytes, universe: int = 0, number: int = 0) -> bytes:
    """One ArtDmx packet (protocol 14). `number`: 1..255 so the node can drop late ones, 0: not counted."""
    if len(frame) != 512:
        raise ValueError("a frame needs exactly 512 values")
    return (b"Art-Net\x00" + struct.pack("<H", 0x5000) + struct.pack(">H", 14) + bytes((number & 0xFF, 0))
            + struct.pack("<H", universe) + struct.pack(">H", len(frame)) + bytes(frame))


class ArtNet:
    def __init__(self, host: str, universe: int = 0, port: int = PORT):
        if not 0 <= universe < 32768:
            raise ValueError("universe od 0 do 32767")
        self.to, self.universe, self.number, self._socket = (address(host), port), universe, 0, None

    def __enter__(self) -> "ArtNet":
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.send(DARK)
        except BaseException:
            self._socket.close()
            raise
        return self

    def __exit__(self, *_) -> None:
        try:
            for _ in range(3):                          # a packet may get lost: darkness is said three times
                self.send(DARK)
                time.sleep(0.025)
        except OSError:
            pass
        finally:
            self._socket.close()

    def send(self, frame: bytes) -> None:
        self.number = self.number % 255 + 1
        self._socket.sendto(packet(frame, self.universe, self.number), self.to)
