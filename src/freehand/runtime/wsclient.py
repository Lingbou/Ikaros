"""A WebSocket client for the Responses API's WebSocket mode, standard library only (the runtime runs on Python 3.9
with no packages). Text frames of JSON in both directions; enough of RFC 6455 for that: the handshake, masked client
frames, fragmented server messages, ping and close."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import urllib.parse
import urllib.request
from typing import Any, Callable

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class HandshakeError(Exception):
    """The server did not switch protocols: *status* and *body* are its HTTP answer."""

    def __init__(self, status: int, body: str, headers: dict[str, str]) -> None:
        super().__init__(f"HTTP {status}")
        self.status, self.body, self.headers = status, body, headers


class Closed(Exception):
    """The connection ended (a close frame, or the socket went away)."""


def _proxy_for(scheme: str, host: str) -> str | None:
    """Return an HTTP(S) proxy URL for *host* when configured and not bypassed by NO_PROXY."""
    if not host or host in ("127.0.0.1", "localhost", "::1") or urllib.request.proxy_bypass(host):
        return None
    proxies = urllib.request.getproxies()
    http_scheme = "https" if scheme in ("wss", "https") else "http"
    proxy = proxies.get(http_scheme) or proxies.get("http")
    return proxy if proxy and proxy.startswith(("http://", "https://")) else None


def _connect(host: str, port: int, scheme: str, timeout: float,
             on_socket: Callable[[socket.socket], Any] | None = None) -> socket.socket:
    proxy_url = _proxy_for(scheme, host)
    if not proxy_url:
        raw = socket.create_connection((host, port), timeout=timeout)
        if on_socket is not None:
            on_socket(raw)
        return raw
    p = urllib.parse.urlparse(proxy_url)
    phost, pport = p.hostname or "", p.port or (443 if p.scheme == "https" else 8080)
    raw = socket.create_connection((phost, pport), timeout=timeout)
    if on_socket is not None:
        on_socket(raw)
    if p.scheme == "https":
        raw = ssl.create_default_context().wrap_socket(raw, server_hostname=phost)
        if on_socket is not None:
            on_socket(raw)
    req = [f"CONNECT {host}:{port} HTTP/1.1", f"Host: {host}:{port}"]
    if p.username is not None:
        creds = f"{urllib.parse.unquote(p.username)}:{urllib.parse.unquote(p.password or '')}".encode("utf-8")
        req.append("Proxy-Authorization: Basic " + base64.b64encode(creds).decode("ascii"))
    raw.sendall(("\r\n".join(req) + "\r\n\r\n").encode("utf-8"))
    buf = b""
    while not buf.endswith(b"\r\n\r\n"):
        # Read 1 byte at a time so we never consume tunnel payload bytes past the CONNECT header boundary.
        chunk = raw.recv(1)
        if not chunk:
            raw.close()
            raise Closed("the proxy closed during CONNECT")
        buf += chunk
        if len(buf) > 65536:
            raw.close()
            raise Closed("proxy CONNECT response too large")
    first = buf.split(b"\r\n", 1)[0].decode("latin-1")
    parts = first.split()
    code = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    if code != 200:
        raw.close()
        raise HandshakeError(code or 502, first, {})
    return raw


class WebSocket:
    def __init__(self, url: str, headers: dict[str, str], timeout: float = 1800.0,
                 handshake_timeout: float = 15.0,
                 on_socket: Callable[[socket.socket], Any] | None = None) -> None:
        u = urllib.parse.urlparse(url)
        secure = u.scheme in ("wss", "https")
        host, port = u.hostname or "", u.port or (443 if secure else 80)
        ht = min(timeout, handshake_timeout)
        raw = _connect(host, port, u.scheme, ht, on_socket=on_socket)
        self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host) if secure else raw
        if secure and on_socket is not None:
            on_socket(self.sock)
        self.sock.settimeout(ht)
        self._send_lock = threading.Lock()
        self._buf = b""
        self.closed = False
        try:
            key = base64.b64encode(os.urandom(16)).decode()
            path = (u.path or "/") + (f"?{u.query}" if u.query else "")
            lines = [f"GET {path} HTTP/1.1", f"Host: {u.netloc}", "Upgrade: websocket", "Connection: Upgrade",
                     f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
            lines += [f"{k}: {v}" for k, v in headers.items()]
            self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("utf-8"))
            while b"\r\n\r\n" not in self._buf:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise Closed("the connection closed during the handshake")
                self._buf += chunk
            head, _, self._buf = self._buf.partition(b"\r\n\r\n")
            first, *rest = head.decode("latin-1").split("\r\n")
            got = {k.strip().lower(): v.strip() for k, _, v in (h.partition(":") for h in rest)}
            status = int(first.split()[1]) if len(first.split()) > 1 and first.split()[1].isdigit() else 0
            if status != 101:
                body = self._buf
                want = int(got.get("content-length") or 0)
                while len(body) < want:
                    chunk = self.sock.recv(65536)
                    if not chunk:
                        break
                    body += chunk
                self.close()
                raise HandshakeError(status, body.decode("utf-8", "replace"), got)
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
            if got.get("sec-websocket-accept") != accept:
                self.close()
                raise Closed("the server's handshake did not match")
            self.sock.settimeout(timeout)
        except BaseException:
            self.close()
            raise

    def send_json(self, obj: Any) -> None:
        self._send(0x1, json.dumps(obj).encode("utf-8"))

    def _send(self, opcode: int, data: bytes) -> None:
        n, mask = len(data), os.urandom(4)
        if n < 126:
            head = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
        elif n < 65536:
            head = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data)) if n < 4096 else _mask(data, mask)
        with self._send_lock:                     # a steer is sent from another thread than the one reading
            if self.closed:
                raise Closed("the connection is closed")
            self.sock.sendall(head + mask + masked)

    def _read(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise Closed("the connection closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def recv_json(self) -> Any:
        message, opcode = b"", 0
        while True:
            b1, b2 = self._read(2)
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else b""
            payload = self._read(n)
            if mask:
                payload = _mask(payload, mask)
            op = b1 & 0x0F
            if op == 0x9:                         # ping: answer, keep reading
                self._send(0xA, payload)
                continue
            if op == 0xA:
                continue
            if op == 0x8:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 0
                raise Closed(f"closed by the server ({code}) {payload[2:].decode('utf-8', 'replace')}".strip())
            if op in (0x1, 0x2):
                opcode = op
            message += payload
            if b1 & 0x80:
                return json.loads(message.decode("utf-8")) if opcode == 0x1 else None

    def close(self) -> None:
        with self._send_lock:
            if self.closed:
                return
            self.closed = True
        try:
            self.sock.shutdown(socket.SHUT_RDWR)      # unblocks a read waiting in another thread
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def _mask(data: bytes, mask: bytes) -> bytes:
    """XOR with the 4-byte mask, a word at a time (a request carries the whole transcript)."""
    n = len(data)
    key = int.from_bytes((mask * (n // 4 + 1))[:n], "big") if n else 0
    return (int.from_bytes(data, "big") ^ key).to_bytes(n, "big") if n else b""
