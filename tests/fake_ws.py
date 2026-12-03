"""A scripted Responses API in WebSocket mode, for mid-turn steering. Each script entry answers one response.create:
a list of output items, or {"output": [...], "hold": True, "continue": [...]} for a response that waits (up to a few
seconds) for a `response.steer`, accepts it, ends, and is continued in a new response with the "continue" output (or
not continued when "continue" is None, as the service does after a tool call)."""
from __future__ import annotations

import base64
import hashlib
import json
import queue
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fakes import stream_events

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _frame(obj):
    data = json.dumps(obj).encode()
    n = len(data)
    head = struct.pack("!BB", 0x81, n) if n < 126 else (struct.pack("!BBH", 0x81, 126, n) if n < 65536
                                                         else struct.pack("!BBQ", 0x81, 127, n))
    return head + data


def _read_frame(rfile):
    b1, b2 = rfile.read(2)
    n = b2 & 0x7F
    if n == 126:
        n = struct.unpack("!H", rfile.read(2))[0]
    elif n == 127:
        n = struct.unpack("!Q", rfile.read(8))[0]
    mask = rfile.read(4)
    data = bytes(b ^ mask[i % 4] for i, b in enumerate(rfile.read(n)))
    return b1 & 0x0F, data


class FakeResponsesWS:
    def __init__(self, script, refuse=None):
        self.script = list(script)
        self.creates: list[dict] = []          # every response.create body
        self.steers: list[dict] = []
        self.http: list[dict] = []             # bodies POSTed over HTTP (the fallback)
        self.holding = threading.Event()       # a held response is waiting for a steer
        srv = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                srv.http.append(body)
                entry = srv.script.pop(0) if srv.script else [{"type": "message", "role": "assistant", "content": [
                    {"type": "output_text", "text": "script exhausted"}]}]
                resp = {"id": f"http{len(srv.http)}", "status": "completed", "model": "fake", "output": entry,
                        "usage": {"input_tokens": 10, "output_tokens": 1}}
                data = "".join(f"data: {json.dumps(e)}\n\n" for e in stream_events(resp)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if refuse:
                    self.send_response(refuse)
                    self.send_header("Content-Length", "2")
                    self.end_headers()
                    self.wfile.write(b"no")
                    return
                accept = base64.b64encode(hashlib.sha1((self.headers["Sec-WebSocket-Key"] + GUID).encode()).digest())
                self.send_response(101)
                self.send_header("Upgrade", "websocket")
                self.send_header("Connection", "Upgrade")
                self.send_header("Sec-WebSocket-Accept", accept.decode())
                self.end_headers()
                self.wfile.flush()
                inbox: queue.Queue = queue.Queue()

                def reader():
                    try:
                        while True:
                            op, data = _read_frame(self.rfile)
                            if op == 8:
                                break
                            if op == 1:
                                inbox.put(json.loads(data))
                    except Exception:  # noqa: BLE001
                        inbox.put(None)
                threading.Thread(target=reader, daemon=True).start()
                send = lambda ev: (self.wfile.write(_frame(ev)), self.wfile.flush())   # noqa: E731
                k = 0
                while True:
                    msg = inbox.get()
                    if msg is None or msg.get("type") != "response.create":
                        return
                    srv.creates.append(msg)
                    entry = srv.script.pop(0) if srv.script else [{"type": "message", "role": "assistant",
                                                                   "content": [{"type": "output_text",
                                                                                "text": "script exhausted"}]}]
                    spec = entry if isinstance(entry, dict) else {"output": entry}
                    k += 1
                    resp = {"id": f"resp{k}", "status": "completed", "model": "fake", "output": spec["output"],
                            "usage": {"input_tokens": 100, "output_tokens": 5}}
                    events = list(stream_events(resp))
                    for ev in events[:-1]:
                        send(ev)
                    if not spec.get("hold"):
                        send(events[-1])
                        continue
                    srv.holding.set()
                    try:
                        steer = inbox.get(timeout=10)
                    except queue.Empty:
                        steer = None
                    if steer and steer.get("type") == "response.steer":
                        srv.steers.append(steer)
                        send({"type": "response.steer.accepted", "steer": {"id": "steer1",
                                                                         "previous_response_id": steer.get("previous_response_id")}})
                    send(events[-1])
                    if steer and spec.get("continue") is not None:
                        k += 1
                        nxt = {"id": f"resp{k}", "status": "completed", "model": "fake", "output": spec["continue"],
                               "usage": {"input_tokens": 120, "output_tokens": 3}}
                        for ev in stream_events(nxt):
                            send(ev)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
