"""The Hue bridge's fast mode (Entertainment): one packet carries the colour of every spot, 25 and more a second.

    with HueStream(key, area) as stream:  stream.send({channel: (r, g, b), ...})      # 0..1

The bridge wants an encrypted datagram line (DTLS with a shared key). Python has no such thing of its own, but it ships
the OpenSSL library that does; it is used directly, so nothing has to be installed and the key stays in memory.
This module only carries colours. What they are, and that nothing flashes too fast, is up to who calls it.
"""

from __future__ import annotations

import ctypes as C
import json
from pathlib import Path
import socket
import ssl as _ssl                       # loads the same libraries; also used to talk to the bridge
import struct
import sys
import urllib.request

PORT = 2100
_CIPHER = b"PSK-AES128-GCM-SHA256"
_PSK = C.CFUNCTYPE(C.c_uint, C.c_void_p, C.c_char_p, C.POINTER(C.c_char), C.c_uint, C.POINTER(C.c_ubyte), C.c_uint)


def _library():
    folder = Path(sys.base_prefix) / "DLLs"
    crypto, ssl = C.CDLL(str(folder / "libcrypto-3.dll")), C.CDLL(str(folder / "libssl-3.dll"))
    p, i, l = C.c_void_p, C.c_int, C.c_long
    for lib, name, back, *args in (
            (ssl, "DTLS_client_method", p), (ssl, "SSL_CTX_new", p, p), (ssl, "SSL_CTX_free", None, p),
            (ssl, "SSL_CTX_set_cipher_list", i, p, C.c_char_p), (ssl, "SSL_CTX_set_psk_client_callback", None, p, _PSK),
            (ssl, "SSL_new", p, p), (ssl, "SSL_free", None, p), (ssl, "SSL_set_bio", None, p, p, p), (ssl, "SSL_connect", i, p),
            (ssl, "SSL_write", i, p, C.c_char_p, i), (ssl, "SSL_shutdown", i, p),
            (crypto, "BIO_new_dgram", p, i, i), (crypto, "BIO_ctrl", l, p, i, l, p), (crypto, "BIO_ADDR_new", p),
            (crypto, "BIO_ADDR_free", None, p), (crypto, "BIO_ADDR_rawmake", i, p, i, p, C.c_size_t, C.c_ushort),
            (crypto, "ERR_clear_error", None)):
        call = getattr(lib, name)
        call.restype, call.argtypes = back, list(args)
    return crypto, ssl


class Dtls:
    """A client line to (host, port) with a shared key; OSError when it cannot be opened or written."""

    def __init__(self, host: str, port: int, identity: str, key: bytes, timeout_s: float = 5.0):
        self._crypto, self._ssl_lib = crypto, ssl = _library()
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._context = self._line = None

        def give(_, __, identity_out, identity_max, key_out, key_max):
            name = identity.encode()
            if len(name) + 1 > identity_max or len(key) > key_max:
                return 0
            C.memmove(identity_out, name + b"\0", len(name) + 1)
            C.memmove(key_out, key, len(key))
            return len(key)
        self._give = _PSK(give)                              # kept: OpenSSL calls it during the handshake
        try:
            self._socket.connect((host, port))
            wait = struct.pack("@L", int(timeout_s * 1000))
            self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, wait)
            self._context = ssl.SSL_CTX_new(ssl.DTLS_client_method())
            if not self._context or not ssl.SSL_CTX_set_cipher_list(self._context, _CIPHER):
                raise OSError("szyfrowanie niedostępne")
            ssl.SSL_CTX_set_psk_client_callback(self._context, self._give)
            self._line = ssl.SSL_new(self._context)
            bio = crypto.BIO_new_dgram(self._socket.fileno(), 0)
            peer = crypto.BIO_ADDR_new()
            address = socket.inet_aton(self._socket.getpeername()[0])
            crypto.BIO_ADDR_rawmake(peer, socket.AF_INET, address, 4, socket.htons(port))
            crypto.BIO_ctrl(bio, 32, 0, peer)                # BIO_CTRL_DGRAM_SET_CONNECTED
            crypto.BIO_ADDR_free(peer)
            ssl.SSL_set_bio(self._line, bio, bio)
            crypto.ERR_clear_error()
            if ssl.SSL_connect(self._line) != 1:
                raise OSError("mostek nie przyjął połączenia")
        except BaseException:
            self.close(polite=False)
            raise

    def write(self, data: bytes) -> None:
        if not self._line or self._ssl_lib.SSL_write(self._line, data, len(data)) != len(data):
            raise OSError("połączenie z mostkiem przerwane")

    def close(self, polite: bool = True) -> None:
        if self._line:
            if polite:
                self._ssl_lib.SSL_shutdown(self._line)
            self._ssl_lib.SSL_free(self._line)
        if self._context:
            self._ssl_lib.SSL_CTX_free(self._context)
        self._line = self._context = None
        self._socket.close()


def packet(area: str, colours: dict[int, tuple], number: int = 0) -> bytes:
    """One message of the bridge's stream: the area's id, then every channel with its colour."""
    out = b"HueStream" + bytes([2, 0, number & 255, 0, 0, 0, 0]) + area.encode("ascii")
    for channel, rgb in sorted(colours.items()):
        out += struct.pack(">B3H", channel, *(round(65535 * min(1.0, max(0.0, v))) for v in rgb))
    return out


class HueStream:
    def __init__(self, key: dict, area: str, port: int = PORT):
        self.key, self.area, self.port, self.number, self._line = key, area, port, 0, None

    def _ask(self, method: str, path: str, body: dict | None = None):
        tls = _ssl.create_default_context()                  # the bridge signs its own certificate; it is at home
        tls.check_hostname, tls.verify_mode = False, _ssl.CERT_NONE
        request = urllib.request.Request(f"https://{self.key['host']}{path}", None if body is None else json.dumps(body).encode(),
                                         {"hue-application-key": self.key["username"]}, method=method)
        return urllib.request.urlopen(request, timeout=5, context=tls)

    def _action(self, action: str) -> None:
        self._ask("PUT", f"/clip/v2/resource/entertainment_configuration/{self.area}", {"action": action}).close()

    def __enter__(self) -> "HueStream":
        with self._ask("GET", "/auth/v1") as reply:
            identity = reply.headers["hue-application-id"]
        self._action("start")
        try:
            self._line = Dtls(self.key["host"], self.port, identity, bytes.fromhex(self.key["clientkey"]))
        except BaseException:
            self._action("stop")
            raise
        return self

    def send(self, colours: dict[int, tuple]) -> None:
        self._line.write(packet(self.area, colours, self.number))
        self.number += 1

    def __exit__(self, *_) -> None:
        line, self._line = self._line, None
        if line:
            line.close()
        self._action("stop")                                 # the lamps go back under the bridge's own control
