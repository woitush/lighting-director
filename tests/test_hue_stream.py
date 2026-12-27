"""The Hue fast mode against OpenSSL's own test server on this computer: no bridge and no lamp is touched."""
from pathlib import Path
import socket
import subprocess
import threading
import time

import pytest

from lightshow.hue_stream import Dtls, HueStream, packet

AREA, KEY = "01234567-89ab-cdef-0123-456789abcdef", bytes(range(16))
OPENSSL = r"C:\Program Files\Git\usr\bin\openssl.exe"      # Git's Unix-like build: the native Windows one's test server never answers

needs_openssl = pytest.mark.skipif(not Path(OPENSSL).is_file(), reason="brak serwera próbnego OpenSSL")


def test_the_packet_is_what_the_bridge_reads():
    got = packet(AREA, {1: (1.0, 0.5, 0.0), 0: (2.0, -1.0, 0.0)}, 258)
    assert got[:16] == b"HueStream\x02\x00\x02\x00\x00\x00\x00" and got[16:52] == AREA.encode()
    assert got[52:] == bytes([0, 255, 255, 0, 0, 0, 0, 1, 255, 255, 128, 0, 0, 0])


class Server:
    def __init__(self, key=KEY):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("127.0.0.1", 0)); self.port = s.getsockname()[1]
        self.process = subprocess.Popen([OPENSSL, "s_server", "-dtls1_2", "-accept", f"127.0.0.1:{self.port}", "-nocert", "-quiet", "-psk", key.hex(),
                                         "-psk_identity", "lampy", "-cipher", "PSK-AES128-GCM-SHA256"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.got = b""
        threading.Thread(target=self._read, daemon=True).start()
        end = time.monotonic() + 20                       # a busy computer may take seconds to start it
        while f"127.0.0.1:{self.port} " not in subprocess.run(["netstat", "-an", "-p", "UDP"], capture_output=True, text=True).stdout:
            if time.monotonic() > end or self.process.poll() is not None:
                self.close()
                raise RuntimeError("the test server did not start")
            time.sleep(0.05)

    def _read(self):
        while piece := self.process.stdout.read1(4096):
            self.got += piece

    def close(self):
        self.process.kill(); self.process.wait()


@pytest.fixture
def server():
    made = []
    yield lambda *a: made.append(Server(*a)) or made[-1]
    for one in made:
        one.close()


@needs_openssl
def test_the_line_opens_and_every_packet_arrives(server):
    there = server()
    line = Dtls("127.0.0.1", there.port, "lampy", KEY)
    sent = b""
    for n in range(50):
        one = packet(AREA, {c: (n / 50, 0, 1) for c in range(6)}, n)
        line.write(one); sent += one; time.sleep(0.01)
    end = time.monotonic() + 3
    while len(there.got) < len(sent) and time.monotonic() < end:
        time.sleep(0.02)
    line.close()
    assert there.got == sent
    with pytest.raises(OSError):
        line.write(b"x")


@needs_openssl
def test_a_wrong_key_or_nobody_there_ends_quickly(server):
    there = server(bytes(16))
    for port in (there.port, 1):
        t = time.monotonic()
        with pytest.raises(OSError):
            Dtls("127.0.0.1", port, "lampy", KEY, timeout_s=1.0)
        assert time.monotonic() - t < 12


@needs_openssl
def test_the_zone_is_always_stopped(server, monkeypatch):
    there, asked = server(), []

    class Reply:
        headers = {"hue-application-id": "lampy"}
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def close(self): pass
    monkeypatch.setattr(HueStream, "_ask", lambda self, method, path, body=None: asked.append(body) or Reply())
    key = {"host": "127.0.0.1", "username": "u", "clientkey": KEY.hex()}
    with pytest.raises(RuntimeError):
        with HueStream(key, AREA, there.port) as stream:
            stream.send({0: (1, 0, 0)})
            raise RuntimeError
    assert asked == [None, {"action": "start"}, {"action": "stop"}]
    asked.clear()
    with pytest.raises(OSError):
        HueStream(key | {"clientkey": "00" * 15 + "01"}, AREA, there.port).__enter__()
    assert asked[-1] == {"action": "stop"}
