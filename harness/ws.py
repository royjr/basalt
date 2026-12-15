"""A WebSocket on a request the agent's server took (RFC 6455, server side, no extensions): live voice's line, which
carries the microphone up and what was heard (and, later, the voice) down at once. accept(handler) answers the upgrade
and returns a socket with recv() and send(); it is the server's own thread from then on."""
from __future__ import annotations

import base64
import hashlib
import struct
import threading

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
TEXT, BINARY, CLOSE, PING, PONG = 1, 2, 8, 9, 10
MAX = 4 << 20                                  # a frame bigger than this is not voice: the socket closes


class Closed(Exception):
    pass


class Socket:
    def __init__(self, h):
        self.r = h.rfile                       # what the request's reader already holds is read from here first
        self.sock = h.connection
        self.lock = threading.Lock()
        self.closed = False

    def _read(self, n: int) -> bytes:
        b = self.r.read(n)
        if len(b) < n:
            raise Closed()
        return b

    def recv(self):
        """The next message, as (TEXT, str) or (BINARY, bytes); None once it closes. Pings are answered here."""
        parts, op0 = [], None
        while True:
            b0, b1 = self._read(2)
            fin, op, n = b0 & 0x80, b0 & 0x0F, b1 & 0x7F
            if not b1 & 0x80:                  # a browser always masks what it sends
                self.close(1002)
                return None
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            if n > MAX:
                self.close(1009)
                return None
            key = self._read(4)
            data = bytes(c ^ key[i & 3] for i, c in enumerate(self._read(n))) if n < 256 else _unmask(self._read(n), key)
            if op == CLOSE:
                self.close()
                return None
            if op == PING:
                self.send(data, PONG)
                continue
            if op == PONG:
                continue
            if op != 0:
                op0 = op
            parts.append(data)
            if sum(map(len, parts)) > 8 * 1024 * 1024:     # one message in endless pieces: refused, not kept in memory
                raise Closed("message too large")
            if fin:
                msg = b"".join(parts)
                return (TEXT, msg.decode("utf-8", "replace")) if op0 == TEXT else (BINARY, msg)

    def send(self, data, op: int | None = None):
        if isinstance(data, str):
            data, op = data.encode(), op or TEXT
        op = op or BINARY
        n = len(data)
        head = bytes([0x80 | op]) + (bytes([n]) if n < 126 else bytes([126]) + struct.pack(">H", n) if n < 65536
                                     else bytes([127]) + struct.pack(">Q", n))
        with self.lock:
            if self.closed and op != CLOSE:
                raise Closed()
            self.sock.sendall(head + data)

    def close(self, code: int = 1000):
        if self.closed:
            return
        try:
            self.send(struct.pack(">H", code), CLOSE)
        except OSError:
            pass
        self.closed = True


def _unmask(data: bytes, key: bytes) -> bytes:
    k = (key * (len(data) // 4 + 1))[:len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(k, "big")).to_bytes(len(data), "big")


def accept(h) -> Socket | None:
    """Answers the upgrade (or a 400 when it isn't one) and hands back the socket."""
    key = h.headers.get("Sec-WebSocket-Key") or ""
    if (h.headers.get("Upgrade") or "").lower() != "websocket" or not key:
        h._error(400, "a WebSocket upgrade was expected")
        return None
    h.send_response(101, "Switching Protocols")
    h.send_header("Upgrade", "websocket")
    h.send_header("Connection", "Upgrade")
    h.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode())
    h.end_headers()
    h.wfile.flush()
    h.close_connection = True                  # this connection is the socket's now, never another request's
    return Socket(h)
