"""Model providers: how the transcript is sent to an API and how the reply is added back to it.

Each provider keeps the transcript in its own API's native format, so what the model edits in transcript.json is what
is sent. The agent loop only uses this interface:

  image_part                  what an image is called in this API's transcript format (fills {image_part} in the prompt)
  user(parts)                 a user message from Responses-style parts (input_text / input_image)
  note(text)                  a harness note or status line; add_note(agent, text) appends one where the API allows
  tool_result(call_id, text)  the result of one tool call
  digest(resp)                (items to append, tool calls, reply text) from a normalized response
  open_calls(items)           call IDs that have no result yet (after an interrupt)
  pair_calls(items, text)     give every call without a result an error result in place (after a crash); returns count
  strip_images / strip_reasoning(items)   recoveries after the API rejects an image or a reasoning item
  send(agent, token, kind)    one model call; returns the normalized response or raises

A normalized response is a dict with "output" (provider-native output), "usage" in the Responses shape
(input_tokens incl. cached, input_tokens_details.cached_tokens / cache_write_tokens, output_tokens), "status"
("completed" or "incomplete"), "incomplete_details" and "model".

Standard library only, except the Anthropic provider, which imports the official `anthropic` SDK when it is used.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import math
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Iterator

try:                                   # imported as freehand.runtime.providers
    from . import auth as _auth
    from .calltrace import mark_cache_points
except ImportError:                    # run as a script (container mode)
    import auth as _auth  # noqa: E402
    from calltrace import mark_cache_points  # noqa: E402

RESPONSES, ANTHROPIC, CHAT = "openai-responses", "anthropic", "openai-chat"


class StreamFailure(Exception):
    """The stream reported a failure (`response.failed` or an `error` event) after the HTTP 200."""

    def __init__(self, code: str | None, body: str, retry_after: float | None = None):
        super().__init__(f"{code or 'error'}: {body[:2000]}")
        self.code = code
        self.body = body
        self.retry_after = retry_after
        if retry_after is None:
            try:
                data = json.loads(body)
                error = data.get("error") or data
                self.retry_after = _retry_after({"Retry-After": float(error["retry_after_ms"]) / 1000})
            except (ValueError, TypeError, KeyError, AttributeError):
                pass


class StreamInterrupted(Exception):
    """The stream ended before its final event; the request did not succeed."""


def iter_sse(lines: Any) -> Iterator[tuple[str | None, str]]:
    """(event, data) pairs from a server-sent-events byte stream."""
    event: str | None = None
    data: list[str] = []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = None, []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)
    if data:
        yield event, "\n".join(data)


def read_stream(lines: Any, listener: Callable[[str, dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """Assemble a streamed Responses API call into the response object a non-streamed call returns.
    Output items come from `response.output_item.done` (complete items, including encrypted reasoning); the final
    `response.completed` (or `response.incomplete`) supplies status and usage. Anything else is a failure."""
    items: list[tuple[int, dict[str, Any]]] = []
    for event, data in iter_sse(lines):
        if data.strip() == "[DONE]":
            break
        try:
            d = json.loads(data)
        except json.JSONDecodeError:
            continue
        kind = d.get("type") or event or ""
        if listener:
            listener(kind, d)
        if kind == "response.output_item.done" and isinstance(d.get("item"), dict):
            items.append((int(d.get("output_index", len(items))), d["item"]))
        elif kind in ("response.completed", "response.incomplete"):
            final = dict(d.get("response") or {})
            if items:
                final["output"] = [it for _, it in sorted(items, key=lambda p: p[0])]
            return final
        elif kind == "response.failed":
            err = (d.get("response") or {}).get("error") or {}
            raise StreamFailure(err.get("code"), json.dumps({"error": err}))
        elif kind == "error":
            raise StreamFailure(d.get("code") or (d.get("error") or {}).get("code"), data)
    raise StreamInterrupted("the stream ended before response.completed")


def check_json_reply(data: Any, complete: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """A non-streamed reply that came with HTTP 200. Some services (gateways, compatible APIs) report failures in a
    200 body, or a connection cut short leaves a body that parses but is not a finished response: an "error" body is
    a StreamFailure, anything *complete* does not accept a StreamInterrupted, so the call is retried rather than a
    partial reply kept in the transcript."""
    if not isinstance(data, dict):
        raise StreamInterrupted(f"the API returned {type(data).__name__} instead of a response object")
    if data.get("error"):
        err = data["error"] if isinstance(data["error"], dict) else {"message": str(data["error"])}
        raise StreamFailure(err.get("code") or err.get("type"), json.dumps({"error": err}))
    if not complete(data):
        raise StreamInterrupted("the API returned an unfinished response: " + json.dumps(data)[:500])
    return data


class HTTPStatusError(Exception):
    """An API answered with an error status. call_model turns it into a ModelError and decides on retries."""

    def __init__(self, status: int, body: str, retry_after: float | None = None) -> None:
        super().__init__(f"HTTP {status}")
        self.status, self.body, self.retry_after = status, body, retry_after


def _retry_after(headers: Any) -> float | None:
    raw = headers.get("Retry-After") if headers else None
    if raw is None and headers:
        raw = headers.get("retry-after")
    if raw is None:
        return None
    try:
        seconds = float(raw)
    except (TypeError, ValueError):
        try:
            seconds = parsedate_to_datetime(str(raw)).timestamp() - time.time()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, seconds) if math.isfinite(seconds) else None


def response_timeout(agent: Any) -> float:
    value = agent.cfg.get("stream_idle_timeout_ms")
    return max(0.001, float(300000 if value is None else value) / 1000)


def _data_url(url: str) -> tuple[str, str] | None:
    """(media type, base64 data) from a data: URL."""
    if not url.startswith("data:") or ";base64," not in url:
        return None
    head, data = url[5:].split(";base64,", 1)
    return head, data


def _text(parts: Any) -> str:
    if isinstance(parts, str):
        return parts
    return "".join(p.get("text", "") for p in parts or [] if isinstance(p, dict) and p.get("type") in ("text", "output_text"))


IMAGE_REMOVED = "[harness] an attached image was removed because the API rejected it as invalid image data]"


# ----------------------------------------------------------------------------------------------------------------- #
class Responses:
    """OpenAI Responses API (also the ChatGPT sign-in route). The transcript is the `input` item list."""

    name = RESPONSES
    api_base = "https://api.openai.com/v1"
    api_key_env = "OPENAI_API_KEY"
    image_part = "an input_image part"

    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        return {"type": "message", "role": "user", "content": parts}

    def note(self, text: str) -> dict[str, Any]:
        return {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]}

    def add_note(self, agent: Any, text: str) -> None:
        agent.items.append(self.note(text))

    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Each output goes after the run of calls and outputs its call belongs to."""
        have = {it.get("call_id") for it in items if it.get("type") == "function_call_output"}
        out: list[dict[str, Any]] = []
        pending: list[Any] = []
        added = 0
        for it in items + [{}]:
            if pending and it.get("type") not in ("function_call", "function_call_output"):
                out += [{"type": "function_call_output", "call_id": c, "output": text} for c in pending]
                added += len(pending)
                pending = []
            if it:
                out.append(it)
            if it.get("type") == "function_call" and it.get("call_id") not in have:
                pending.append(it.get("call_id"))
        items[:] = out
        return added

    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        return {"type": "function_call_output", "call_id": call_id, "output": output}

    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        kept: list[dict[str, Any]] = []
        text = ""
        for it in resp.get("output") or []:
            t = it.get("type")
            if t == "reasoning":
                if keep_reasoning and it.get("encrypted_content"):
                    kept.append({k: it[k] for k in ("type", "id", "summary", "encrypted_content", "content") if k in it})
            elif t == "message" and it.get("role") == "user":     # steered in mid-turn: the person's words
                kept.append(it)
            elif t == "message":
                kept.append({"type": "message", "role": it.get("role", "assistant"), "id": it.get("id"),
                             "content": it.get("content", [])})
                text += _text(it.get("content"))
            elif t == "function_call":
                kept.append({k: it[k] for k in ("type", "id", "call_id", "name", "arguments") if k in it})
            else:
                kept.append(it)
        calls = [{"call_id": it.get("call_id"), "name": it.get("name"), "arguments": it.get("arguments") or "{}"}
                 for it in resp.get("output") or [] if it.get("type") == "function_call"]
        return kept, calls, text

    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        answered = {i.get("call_id") for i in items if i.get("type") == "function_call_output"}
        return [i.get("call_id") for i in items if i.get("type") == "function_call" and i.get("call_id") not in answered]

    def strip_images(self, items: list[dict[str, Any]]) -> int:
        removed = 0
        for it in items:
            content = it.get("content")
            if not isinstance(content, list):
                continue
            kept: list[dict[str, Any]] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") == "input_image":
                    removed += 1
                    kept.append({"type": "input_text", "text": IMAGE_REMOVED})
                else:
                    kept.append(part)
            it["content"] = kept
        return removed

    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        kept = [it for it in items if it.get("type") != "reasoning"]
        removed = len(items) - len(kept)
        items[:] = kept
        return removed

    # Output items go back without their IDs: with store=false nothing refers to them, and an
    # upstream that pools connections rejects an ID minted on another connection
    # ("input item ID does not belong to this connection", 2 of 6 replays of one request, 0 of 6 without IDs).
    UNSENT_ID = ("message", "reasoning", "function_call")

    @staticmethod
    def sendable(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What of the transcript can go out. With store=false a reasoning item verifies only by its encrypted content,
        so one without it (cut off, or written by hand) would fail every later request; it stays in the transcript."""
        return [it for it in items if not (isinstance(it, dict) and it.get("type") == "reasoning"
                                           and not it.get("encrypted_content"))]

    def body(self, agent: Any, plan: bool) -> dict[str, Any]:
        cfg = agent.cfg
        items = [{k: v for k, v in it.items() if k != "id"} if it.get("type") in self.UNSENT_ID and "id" in it else it
                 for it in self.sendable(agent.items)]
        effort = cfg.get("reasoning_effort") or "medium"
        body: dict[str, Any] = {
            "model": deployment(cfg["model"], cfg.get("accounts")), "instructions": agent.prompt, "input": items, "tools": agent.tools,
            "parallel_tool_calls": bool(cfg.get("parallel_tool_calls", True)),
            "reasoning": {"effort": effort},
            "store": False, "include": ["reasoning.encrypted_content"],
            "stream": bool(cfg.get("stream", True)) or plan,       # a ChatGPT sign-in requires streaming
        }
        if cfg.get("reasoning_summary"):
            body["reasoning"]["summary"] = cfg["reasoning_summary"]
        if cfg.get("prompt_cache_key", True):
            body["prompt_cache_key"] = agent.meta["session_id"]
        if cfg.get("max_output_tokens") and not plan:            # rejected with a ChatGPT sign-in
            body["max_output_tokens"] = int(cfg["max_output_tokens"])
        return body

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        cfg = agent.cfg
        body = self.body(agent, kind == "chatgpt")
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if cfg.get("prompt_cache_key", True):
            # Session affinity. Without this header the ChatGPT sign-in route sent each call to a different cache:
            # 0 of 4 calls hit it on a 8K-token prefix; with it, 98% of the prefix was cached (2026-10-11).
            headers["session_id"] = str(uuid.UUID(agent.meta["session_id"]))
        url = str(cfg["api_base"]).rstrip("/") + "/responses"
        agent.sending(body, "input")
        if self.steerable(agent):
            ws = _wsclient()
            try:
                return self.send_ws(agent, url, headers, body)
            except ws.HandshakeError as exc:
                if exc.status in (401, 429) or exc.status >= 500:
                    raise HTTPStatusError(exc.status, exc.body, _retry_after(exc.headers)) from None
                agent.fallback_http(f"WebSocket mode refused (HTTP {exc.status}).")
            except (ws.Closed, OSError, TimeoutError) as exc:
                agent._check_cancel()
                # Corporate proxies or firewalls often block WebSocket upgrades or direct TCP; fall back to HTTP SSE.
                agent.fallback_http(f"WebSocket connection failed ({exc}).")
        agent._last_transport = "http"
        agent._response_started = False
        out = _post(agent, url, headers, body, lambda resp: read_stream(resp, agent._on_stream))
        # read_stream returns only a completed or incomplete response; a service that ignored "stream" (or a JSON
        # route) answers with one object, which must be one too.
        return check_json_reply(out, lambda d: d.get("status") in ("completed", "incomplete")
                                and isinstance(d.get("output", []), list))


    def steerable(self, agent: Any) -> bool:
        """Whether this call goes over the WebSocket mode, where a message typed while the model works steers the
        running response (`response.steer`) instead of waiting for the next call. Only for an interface someone types
        into, and by default only where it exists: the GPT-6 family at OpenAI itself. `mid_turn_steering`: "auto",
        true or false."""
        cfg = agent.cfg
        setting = cfg.get("mid_turn_steering", "auto")
        if setting in (False, "off") or not getattr(agent, "steerable", False) or getattr(agent, "_ws_off", False):
            return False
        if setting in (True, "on"):
            return True
        host = urllib.parse.urlparse(str(cfg.get("api_base") or "")).hostname
        slug = str(cfg.get("model") or "").split("/")[-1].lower()
        return host == "api.openai.com" and bool(re.match(r"gpt-(?:[6-9]|\d{2,})(?:[.\-]|$)", slug))

    def send_ws(self, agent: Any, url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
        """One model call over a WebSocket, steerable while it runs. A message the person sends meanwhile goes out as
        `response.steer`; once accepted, the service ends the response at its current item and continues in a new
        one that has the message. The responses of such a chain come back as one: their output items in order, with
        each steered message as a user message where it went in (`_steered` lists them, so the agent takes them out
        of its inbox), and the last one's status and usage (the earlier ones are counted here). A response that ends
        in a tool call is not continued by the service: what was steered at it stays in the inbox for the next call."""
        ws_mod = _wsclient()
        with _SocketTracker(agent) as tracker:
            agent._last_transport = "websocket"
            ws = ws_mod.WebSocket("ws" + url[len("http"):] if url.startswith("http") else url, headers,
                                  timeout=response_timeout(agent), on_socket=tracker.track)
            agent._response_started = True
            request = {k: v for k, v in body.items() if k not in ("stream", "background")}
            request["type"] = "response.create"
            lock = threading.Lock()
            state: dict[str, Any] = {"current": None, "pending": [], "accepted": [], "early": [], "open": True}

            def send_steer(text: str) -> bool:        # with the lock held
                try:
                    ws.send_json({"type": "response.steer", "previous_response_id": state["current"], "input": text})
                except Exception:  # noqa: BLE001  -- not steered: it waits in the inbox for the next call
                    return False
                state["pending"].append(text)
                return True

            def steer(text: str) -> bool:
                with lock:
                    if not state["open"]:
                        return False
                    if state["current"] is None:      # before the response has an id: sent as soon as it has one
                        state["early"].append(text)
                        return True
                    return send_steer(text)

            output: list[dict[str, Any]] = []
            consumed: list[str] = []
            items: list[tuple[int, dict[str, Any]]] = []
            last: dict[str, Any] | None = None
            streaming = True                                  # a response of the chain is under way
            agent._resp = ws
            try:
                agent._steer = steer                          # before the request: a message typed at once is not lost
                ws.send_json(request)
                while True:
                    try:
                        d = ws.recv_json()
                    except (ws_mod.Closed, OSError) as exc:
                        raise StreamInterrupted(f"the WebSocket closed before the response finished ({exc})") from None
                    if not isinstance(d, dict):
                        continue
                    kind = str(d.get("type") or "")
                    ended = False
                    if kind == "response.steer.accepted":
                        with lock:
                            if state["pending"]:
                                state["accepted"].append(state["pending"].pop(0))
                    elif kind == "response.steer.failed":
                        with lock:
                            if state["pending"]:
                                state["pending"].pop(0)
                    else:
                        if kind == "response.created":
                            with lock:
                                if state["current"] is not None:      # a continuation: it carries what was steered in
                                    output.extend(self.user([{"type": "input_text", "text": t}])
                                                  for t in state["accepted"])
                                    consumed.extend(state["accepted"])
                                    state["accepted"] = []
                                state["current"] = (d.get("response") or {}).get("id")
                                early, state["early"] = state["early"], []
                                for text in early:
                                    send_steer(text)
                            items, streaming = [], True
                        agent._on_stream(kind, d)
                        if kind == "response.output_item.done" and isinstance(d.get("item"), dict):
                            items.append((int(d.get("output_index", len(items))), d["item"]))
                        elif kind in ("response.completed", "response.incomplete"):
                            final = dict(d.get("response") or {})
                            if items:
                                final["output"] = [it for _, it in sorted(items, key=lambda p: p[0])]
                            output.extend(final.get("output") or [])
                            if last is not None:
                                agent.account(last)               # an earlier response of the chain
                            last, streaming = final, False
                            ended = True
                        elif kind == "response.failed":
                            err = (d.get("response") or {}).get("error") or {}
                            raise StreamFailure(err.get("code"), json.dumps({"error": err}))
                        elif kind == "error":
                            raise StreamFailure(d.get("code") or (d.get("error") or {}).get("code"), json.dumps(d))
                    if not streaming and (ended or kind.startswith("response.steer.")):
                        with lock:
                            calls = any(it.get("type") == "function_call" for it in last.get("output") or [])
                            if calls or not (state["pending"] or state["accepted"]):
                                state["current"], state["open"] = None, False   # what is left waits in the inbox
                                break
                            # else a steer is still to be answered, or its continuation is still to come
            finally:
                with lock:
                    state["open"] = False
                agent._steer = None
                agent._resp = None
                ws.close()
        result = dict(last or {})
        result["output"] = output
        result["_steered"] = consumed
        return result


def _wsclient() -> Any:
    try:
        from . import wsclient
    except ImportError:                  # the runtime run as a script: its own directory holds the siblings
        import wsclient  # type: ignore[no-redef]
    return wsclient


def _abort_socket(sock: Any) -> None:
    """Wake a thread blocked in connect/handshake/recv without waiting for a socket timeout."""
    if sock is None:
        return
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        try:
            sock.close()
        except OSError:
            pass


class _SocketTracker:
    """Tracks live sockets of one in-flight call so cancel() cuts it even before response headers arrive."""

    def __init__(self, agent: Any) -> None:
        self.agent = agent
        self._lock = threading.Lock()
        self._socks: list[Any] = []
        self._aborted = False

    def track(self, sock: Any) -> Any:
        if sock is None:
            return sock
        with self._lock:
            if self._aborted or (hasattr(self.agent, "_cancel") and self.agent._cancel.is_set()):
                _abort_socket(sock)
                raise OSError("cancelled")
            self._socks.append(sock)
        return sock

    def abort(self) -> None:
        with self._lock:
            self._aborted = True
            live = list(self._socks)
        for sock in live:
            _abort_socket(sock)

    def __enter__(self) -> _SocketTracker:
        setter = getattr(self.agent, "_set_abort", None)
        if setter is not None:
            setter(self.abort)
        return self

    def __exit__(self, *_: Any) -> None:
        setter = getattr(self.agent, "_set_abort", None)
        if setter is not None:
            setter(None)


def _abortable_opener(tracker: _SocketTracker) -> urllib.request.OpenerDirector:
    def wrap_create(orig: Any) -> Any:
        def create(*args: Any, **kwargs: Any) -> Any:
            return tracker.track(orig(*args, **kwargs))
        return create

    class _HTTPConn(http.client.HTTPConnection):
        def connect(self) -> None:
            self._create_connection = wrap_create(self._create_connection)
            super().connect()

    class _HTTPSConn(http.client.HTTPSConnection):
        def connect(self) -> None:
            self._create_connection = wrap_create(self._create_connection)
            super().connect()
            tracker.track(self.sock)

    class _HTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> Any:
            return self.do_open(_HTTPConn, req)

    class _HTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            # Only the context: Python 3.12 dropped HTTPSHandler._check_hostname and HTTPSConnection's
            # check_hostname argument (the context carries it), and passing either fails every HTTPS call there.
            return self.do_open(_HTTPSConn, req, context=self._context)

    return urllib.request.build_opener(_HTTPHandler(), _HTTPSHandler())


class _TrackedNetStream:
    """Wraps an httpcore NetworkStream so raw and TLS-upgraded sockets are registered for cancel()."""

    def __init__(self, inner: Any, track: Callable[[Any], Any]) -> None:
        self._inner = inner
        self._track = track
        sock = getattr(inner, "_sock", None)
        if sock is None and hasattr(inner, "get_extra_info"):
            sock = inner.get_extra_info("socket")
        track(sock)

    def start_tls(self, *args: Any, **kwargs: Any) -> Any:
        return _TrackedNetStream(self._inner.start_tls(*args, **kwargs), self._track)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def _hook_httpx_sockets(client: Any, tracker: _SocketTracker) -> None:
    http_client = getattr(client, "_client", None)
    if http_client is None:
        return
    transports = [getattr(http_client, "_transport", None)]
    mounts = getattr(http_client, "_mounts", None)
    if isinstance(mounts, dict):
        transports.extend(mounts.values())
    seen: set[int] = set()
    for transport in transports:
        backend = getattr(getattr(transport, "_pool", None), "_network_backend", None)
        if backend is None or id(backend) in seen or not hasattr(backend, "connect_tcp"):
            continue
        seen.add(id(backend))
        orig = backend.connect_tcp

        def connect_tcp(*args: Any, _orig: Any = orig, **kwargs: Any) -> Any:
            return _TrackedNetStream(_orig(*args, **kwargs), tracker.track)

        backend.connect_tcp = connect_tcp


def _post(agent: Any, url: str, headers: dict[str, str], body: dict[str, Any], read_stream: Any) -> dict[str, Any]:
    """POST a JSON body; read a stream when one was asked for (the ChatGPT route sends no Content-Type), else JSON."""
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers=headers)
    try:
        with _SocketTracker(agent) as tracker:
            with _abortable_opener(tracker).open(req, timeout=response_timeout(agent)) as resp:
                agent._response_started = True
                agent._resp = resp
                try:
                    ctype = resp.headers.get("Content-Type") or ""
                    if "event-stream" in ctype or (body.get("stream") and "json" not in ctype):
                        try:
                            return read_stream(resp)
                        except StreamFailure as exc:
                            if exc.retry_after is None:
                                exc.retry_after = _retry_after(resp.headers)
                            raise
                    return json.loads(resp.read().decode("utf-8"))
                finally:
                    agent._resp = None
    except urllib.error.HTTPError as exc:
        raise HTTPStatusError(exc.code, exc.read().decode("utf-8", "replace"), _retry_after(exc.headers)) from None


# ----------------------------------------------------------------------------------------------------------------- #
_INTERLEAVED_HOSTS = ("deepseek.com", "moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com", "bigmodel.cn", "z.ai",
                      "minimax.io", "minimax.cn", "minimaxi.com", "aliyuncs.com", "qwencloud.com")
_INTERLEAVED_RE = re.compile(
    r"^(?:deepseek-(?:reasoner|r\d|v3\.2|v[4-9]|flash)|kimi-k[2-9]|glm-(?:4\.[5-9]|[5-9])|"
    r"minimax-m[2-9]|qwen[3-9]|qwq)", re.I)
_MISTRAL_MODELS = ("mistral", "codestral", "devstral", "ministral", "pixtral")


def _chat_target(api_base: Any, model: Any) -> tuple[str, str, str]:
    host = (urllib.parse.urlparse(str(api_base or "")).hostname or "").lower()
    raw = str(model or "").lower()
    slug = raw.rsplit("/", 1)[-1].split("@", 1)[0]
    return host, raw, slug


def _chat_sends_reasoning(setting: Any, host: str, slug: str, items: list[dict[str, Any]]) -> tuple[bool, bool]:
    """(send_reasoning, fill_empty_on_tool_calls). DeepSeek, Moonshot/Kimi, Z.ai/GLM, MiniMax and Qwen expect earlier
    `reasoning_content` back during tool-call turns (DeepSeek and Kimi reject a missing field with HTTP 400); OpenRouter
    verifies `reasoning_details`. Generic compatible servers often reject unknown fields on assistant messages."""
    interleaved = (any(host.endswith(h) for h in _INTERLEAVED_HOSTS)
                   or bool(_INTERLEAVED_RE.match(slug))
                   or any(isinstance(i, dict) and i.get("reasoning_details") for i in items))
    fill_empty = (any(host.endswith(h) for h in ("deepseek.com", "moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com",
                                                 "bigmodel.cn", "z.ai"))
                  or bool(re.match(r"^(?:deepseek-(?:reasoner|r\d|v[4-9])|kimi-k[2-9]|glm-)", slug)))
    if setting in (True, "on", "true", "always"):
        return True, fill_empty
    if setting in (False, "off", "false", "never"):
        return False, False
    return interleaved or "openrouter.ai" in host, fill_empty


def _chat_effort(effort: Any, host: str, slug: str) -> dict[str, Any]:
    """Use the provider's field names without changing effort levels. `request_extra` overrides these fields."""
    if not effort:
        return {}
    eff = str(effort)
    off = eff in ("none", "off")
    if "openrouter.ai" in host:
        return {"reasoning": {"effort": "none" if off else eff}}
    if host.endswith("deepseek.com") or slug.startswith(("deepseek-reasoner", "deepseek-v3.2", "deepseek-v4")):
        if off:
            return {"thinking": {"type": "disabled"}}
        out: dict[str, Any] = {"thinking": {"type": "enabled"}}
        if slug.startswith(("deepseek-v4", "deepseek-flash")):
            out["reasoning_effort"] = eff
        return out
    if host.endswith(("moonshot.ai", "moonshot.cn", "kimi.ai", "kimi.com")) or slug.startswith(("kimi-k2", "kimi-k3")):
        if slug.startswith("kimi-k3"):
            return {} if off else {"reasoning_effort": eff}
        if slug.startswith("kimi-k2.7"):
            return {"thinking": {"type": "enabled"}}
        if slug.startswith(("kimi-k2.5", "kimi-k2.6")):
            return {"thinking": {"type": "disabled" if off else "enabled"}}
        return {}
    if host.endswith(("bigmodel.cn", "z.ai")) or slug.startswith(("glm-4.5", "glm-4.6", "glm-4.7", "glm-5")):
        if slug.startswith("glm-5.3"):
            return {"thinking": {"type": "enabled"}} if off else {"thinking": {"type": "enabled"},
                                                                  "reasoning_effort": eff}
        return {"thinking": {"type": "disabled" if off else "enabled"}}
    if host.endswith(("minimax.io", "minimax.cn", "minimaxi.com")) or slug.startswith(("minimax-m2", "minimax-m3")):
        if slug.startswith("minimax-m3.1"):
            return {}                                          # MiniMax-M3.1-Flash always thinks; disabled/none -> 400
        if slug.startswith("minimax-m3"):
            return {"thinking": {"type": "disabled" if off else "adaptive"}}
        return {}                                              # MiniMax-M2.x always thinks
    if host.endswith(("aliyuncs.com", "qwencloud.com")):
        if off:
            return {"enable_thinking": False}
        qwen_out: dict[str, Any] = {"enable_thinking": True}
        if slug.startswith(("qwen3.8", "qwen4")):
            qwen_out["reasoning_effort"] = eff
        return qwen_out
    if host.endswith("mistral.ai") or slug.startswith(("mistral-large-4", "mistral-medium-26", "mistral-medium-3")):
        if slug.startswith("mistral-large-4"):
            return {} if off else {"reasoning_effort": eff}
        if slug.startswith(("mistral-medium-26", "mistral-medium-3")):
            return {"reasoning_effort": "none" if off else eff}
        return {}
    if host.endswith("groq.com") and slug.startswith(("gpt-oss", "qwen3")):
        if off:
            return {"reasoning_effort": "none"} if slug.startswith("qwen3") else {}
        return {"reasoning_effort": eff}
    if ("generativelanguage.googleapis.com" in host or slug.startswith(("gemini-2.5", "gemini-3", "gemini-4",
                                                                         "o1", "o3", "o4", "gpt-5", "gpt-6",
                                                                         "grok-3-mini", "grok-4", "qwen3", "qwen4"))):
        if off and "generativelanguage.googleapis.com" in host:
            return {}
        return {"reasoning_effort": eff}
    return {}


def _mistral_id(raw: Any, mapping: dict[str, str]) -> str:
    s = str(raw or "")
    if s in mapping:
        return mapping[s]
    clean = "".join(ch for ch in s if ch.isalnum())
    digest = hashlib.sha256(s.encode("utf-8")).hexdigest()
    cand = (clean[:9] if len(clean) >= 9 else (clean + digest)[:9]) or "call00001"
    used = set(mapping.values())
    while cand in used:
        cand = hashlib.sha256((cand + "x").encode("utf-8")).hexdigest()[:9]
    mapping[s] = cand
    return cand


def _merge_stream_list(acc: list[dict[str, Any]], incoming: Any) -> None:
    """Accumulate streamed indexed dicts (such as OpenRouter `reasoning_details`)."""
    if not isinstance(incoming, list):
        return
    for item in incoming:
        if not isinstance(item, dict):
            continue
        idx = item.get("index")
        if isinstance(idx, int) and 0 <= idx < len(acc) and acc[idx].get("type") == item.get("type"):
            cur = acc[idx]
            for k, v in item.items():
                if k in ("text", "summary", "data", "signature") and isinstance(v, str):
                    cur[k] = str(cur.get(k) or "") + v
                elif v is not None:
                    cur[k] = v
        else:
            acc.append(dict(item))


def _chat_mark_anthropic_cache(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenRouter forwards Anthropic `cache_control` breakpoints on `anthropic/*` models."""
    out = [dict(m) for m in messages]
    targets = [0] + ([len(out) - 1] if len(out) > 1 else [])
    for idx in targets:
        c = out[idx].get("content")
        if isinstance(c, str) and c:
            out[idx] = {**out[idx], "content": [{"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}]}
        elif isinstance(c, list) and c and isinstance(c[-1], dict) and "cache_control" not in c[-1]:
            blocks = list(c)
            blocks[-1] = {**blocks[-1], "cache_control": {"type": "ephemeral"}}
            out[idx] = {**out[idx], "content": blocks}
    return out


class Chat:
    """OpenAI-compatible Chat Completions (OpenRouter, Gemini, DeepSeek, Kimi, Qwen, vLLM, Ollama, ...). The transcript
    is the `messages` list without the system message, which comes from prompt.md."""

    name = CHAT
    api_base = ""                 # no default: set api_base for the service you use
    api_key_env = "OPENAI_API_KEY"
    image_part = "an image_url part"

    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        if all(p.get("type") == "input_text" for p in parts):
            return {"role": "user", "content": "".join(p.get("text", "") for p in parts)}
        content = []
        for p in parts:
            if p.get("type") == "input_image":
                content.append({"type": "image_url", "image_url": {"url": p.get("image_url")}})
            else:
                content.append({"type": "text", "text": p.get("text", "")})
        return {"role": "user", "content": content}

    def note(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    def add_note(self, agent: Any, text: str) -> None:
        agent.items.append(self.note(text))

    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        return {"role": "tool", "tool_call_id": call_id, "content": output}

    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Missing tool messages go right after their assistant message, which must be followed by tool messages."""
        missing = set(self.open_calls(items))
        added = 0
        i = 0
        while i < len(items):
            ids = [c.get("id") for c in items[i].get("tool_calls") or []] if items[i].get("role") == "assistant" else []
            new = [{"role": "tool", "tool_call_id": c, "content": text} for c in ids if c in missing]
            items[i + 1:i + 1] = new
            added += len(new)
            i += 1 + len(new)
        return added

    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        msg = dict(resp.get("output") or {"role": "assistant", "content": ""})
        if not keep_reasoning:
            for k in ("reasoning_content", "reasoning", "reasoning_details"):
                msg.pop(k, None)
        calls = [{"call_id": c.get("id"), "name": (c.get("function") or {}).get("name"),
                  "arguments": (c.get("function") or {}).get("arguments") or "{}"} for c in msg.get("tool_calls") or []]
        return [msg], calls, _text(msg.get("content"))

    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        answered = {i.get("tool_call_id") for i in items if i.get("role") == "tool"}
        return [c.get("id") for i in items if i.get("role") == "assistant" for c in i.get("tool_calls") or []
                if c.get("id") not in answered]

    def strip_images(self, items: list[dict[str, Any]]) -> int:
        removed = 0
        for it in items:
            if isinstance(it.get("content"), list):
                new = []
                for part in it["content"]:
                    if isinstance(part, dict) and part.get("type") == "image_url":
                        removed += 1
                        new.append({"type": "text", "text": IMAGE_REMOVED})
                    else:
                        new.append(part)
                it["content"] = new
        return removed

    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        removed = 0
        for it in items:
            for key in ("reasoning_content", "reasoning", "reasoning_details"):
                if key in it:
                    del it[key]
                    removed += 1
        return removed

    def tools(self, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                  "parameters": t["parameters"]}} for t in specs]

    def body(self, agent: Any) -> dict[str, Any]:
        cfg = agent.cfg
        host, raw, slug = _chat_target(cfg.get("api_base"), cfg.get("model"))
        send_reasoning, fill_empty = _chat_sends_reasoning(cfg.get("send_reasoning", "auto"), host, slug, agent.items)
        mistral = host.endswith("mistral.ai") or slug.startswith(_MISTRAL_MODELS)
        id_map: dict[str, str] = {}
        messages: list[dict[str, Any]] = [{"role": "system", "content": agent.prompt}]
        for it in agent.items:
            role = it.get("role")
            if role == "assistant":
                m = dict(it) if send_reasoning else {
                    k: v for k, v in it.items() if k not in ("reasoning_content", "reasoning", "reasoning_details")}
                has_reasoning = bool(m.get("reasoning_content") or m.get("reasoning") or m.get("reasoning_details"))
                if not m.get("content") and not m.get("tool_calls") and not (send_reasoning and has_reasoning):
                    continue                # nothing to send (a cut-off reply); most APIs reject it
                if m.get("content") is None:
                    m["content"] = ""       # several OpenAI-compatible gateways reject null assistant content
                if send_reasoning and fill_empty and m.get("tool_calls") and "reasoning_content" not in m:
                    m["reasoning_content"] = str(m.get("reasoning") or "")
                if mistral and m.get("tool_calls"):
                    m["tool_calls"] = [{**tc, "id": _mistral_id(tc.get("id"), id_map)} for tc in m["tool_calls"]]
                messages.append(m)
            elif role == "tool" and mistral:
                messages.append({**it, "tool_call_id": _mistral_id(it.get("tool_call_id"), id_map)})
            else:
                if mistral and role == "user" and messages and messages[-1].get("role") == "tool":
                    messages.append({"role": "assistant", "content": "Done."})
                messages.append(it)
        if "openrouter.ai" in host and ("anthropic/" in raw or slug.startswith("claude-")):
            messages = _chat_mark_anthropic_cache(messages)
        stream = bool(cfg.get("stream", True))
        body: dict[str, Any] = {"model": deployment(cfg["model"], cfg.get("accounts")), "messages": messages,
                                "tools": self.tools(agent.tools), "stream": stream}
        if stream and not getattr(agent, "_no_stream_options", False):
            body["stream_options"] = {"include_usage": True}
        if cfg.get("max_output_tokens"):
            key = "max_completion_tokens" if slug.startswith(("o1", "o3", "o4", "gpt-5", "gpt-6")) else "max_tokens"
            body[key] = int(cfg["max_output_tokens"])
        body.update(_chat_effort(cfg.get("reasoning_effort"), host, slug))
        body.update(cfg.get("request_extra") or {})            # explicit user fields always win
        return body

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        if not agent.cfg.get("api_base"):
            raise HTTPStatusError(400, json.dumps({"error": {"message": "openai-chat needs api_base, e.g. "
                                                             "https://openrouter.ai/api/v1"}}))
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if "openrouter.ai" in (urllib.parse.urlparse(str(agent.cfg["api_base"])).hostname or "").lower():
            headers["x-session-id"] = str(uuid.UUID(agent.meta["session_id"]))
        url = str(agent.cfg["api_base"]).rstrip("/") + "/chat/completions"
        body = self.body(agent)
        agent.sending(body, "messages")
        try:
            out = _post(agent, url, headers, body, lambda resp: self.read_stream(resp, agent))
        except HTTPStatusError as exc:
            if exc.status == 400 and "stream_options" in exc.body and body.get("stream_options"):
                agent._no_stream_options = True
                body = self.body(agent)
                agent.sending(body, "messages")
                out = _post(agent, url, headers, body, lambda resp: self.read_stream(resp, agent))
            else:
                raise
        if isinstance(out, dict) and "output" in out and "usage" in out:   # assembled by read_stream
            return out
        # A service that ignored "stream" answers with one JSON response, which must be a finished one.
        return self.from_json(check_json_reply(out, lambda d: bool(d.get("choices")) and isinstance(
            (d["choices"][0] or {}).get("message"), dict) and (d["choices"][0] or {}).get("finish_reason") is not None))

    def from_json(self, data: dict[str, Any]) -> dict[str, Any]:
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        out: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
        if msg.get("tool_calls"):
            out["tool_calls"] = msg["tool_calls"]
        if msg.get("reasoning_content") or msg.get("reasoning"):
            out["reasoning_content"] = msg.get("reasoning_content") or msg.get("reasoning")
        if msg.get("reasoning_details"):
            out["reasoning_details"] = msg["reasoning_details"]
        return {"output": out, "usage": self.usage(data.get("usage") or {}), "model": data.get("model"),
                "status": "incomplete" if choice.get("finish_reason") == "length" else "completed",
                "refusal": {"type": "refusal"} if msg.get("refusal") or choice.get("finish_reason") == "content_filter"
                else None,
                "incomplete_details": {"reason": "length"} if choice.get("finish_reason") == "length" else None}

    @staticmethod
    def usage(u: dict[str, Any]) -> dict[str, Any]:
        details = u.get("prompt_tokens_details") or {}
        cached = int(details.get("cached_tokens") or u.get("prompt_cache_hit_tokens") or 0)
        written = int(details.get("cache_write_tokens") or 0)
        out: dict[str, Any] = {
            "input_tokens": int(u.get("prompt_tokens") or 0),
            "input_tokens_details": {"cached_tokens": cached, "cache_write_tokens": written},
            "output_tokens": int(u.get("completion_tokens") or 0),
            "output_tokens_details": {"reasoning_tokens": int(
                (u.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)},
        }
        if isinstance(u.get("cost"), (int, float)):
            out["cost_usd"] = float(u["cost"])
        return out

    def read_stream(self, lines: Any, agent: Any) -> dict[str, Any]:
        content, reasoning, model, finish = "", "", None, None
        reasoning_details: list[dict[str, Any]] = []
        calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        done = False
        started_reasoning = False
        refused = False
        for _event, data in iter_sse(lines):
            if data.strip() == "[DONE]":
                done = True
                break
            try:
                chunk = json.loads(data)
            except json.JSONDecodeError:
                continue
            if chunk.get("error"):
                err = chunk["error"] if isinstance(chunk["error"], dict) else {"message": str(chunk["error"])}
                raise StreamFailure(err.get("code") or err.get("type"), json.dumps({"error": err}))
            model = chunk.get("model") or model
            if chunk.get("usage"):
                usage = chunk["usage"]
            for choice in chunk.get("choices") or []:
                delta = choice.get("delta") or {}
                refused = refused or bool(delta.get("refusal"))
                if delta.get("reasoning_details"):
                    _merge_stream_list(reasoning_details, delta["reasoning_details"])
                if delta.get("reasoning_content") or delta.get("reasoning"):
                    piece = delta.get("reasoning_content") or delta.get("reasoning")
                    if isinstance(piece, str):
                        if not started_reasoning:
                            started_reasoning = True
                            agent._on_stream("response.reasoning_summary_part.added", {})
                        reasoning += piece
                        agent._on_stream("response.reasoning_summary_text.delta", {"delta": piece})
                if delta.get("content"):
                    content += delta["content"]
                    agent._on_stream("response.output_text.delta", {"delta": delta["content"]})
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(int(tc.get("index", len(calls))),
                                            {"id": None, "type": "function", "function": {"name": "", "arguments": ""}})
                    slot["id"] = tc.get("id") or slot["id"]
                    fn = tc.get("function") or {}
                    slot["function"]["name"] += fn.get("name") or ""
                    slot["function"]["arguments"] += fn.get("arguments") or ""
                    # Keep vendor tool-call fields (e.g. Gemini 2.5/3 `extra_content.google.thought_signature`).
                    for k, v in tc.items():
                        if k not in ("index", "id", "type", "function") and v is not None:
                            if isinstance(v, dict) and isinstance(slot.get(k), dict):
                                slot[k] = {**slot[k], **v}
                            else:
                                slot[k] = v
                finish = choice.get("finish_reason") or finish
        if not done and finish is None:
            raise StreamInterrupted("the stream ended before its final chunk")
        if started_reasoning:
            agent._on_stream("response.reasoning_summary_part.done", {})
        agent._on_stream("response.output_item.done", {})
        agent._on_stream("response.completed", {})
        msg: dict[str, Any] = {"role": "assistant", "content": content or ("" if calls else None)}
        if calls:
            msg["tool_calls"] = [calls[i] for i in sorted(calls)]
            for n, c in enumerate(msg["tool_calls"]):
                c["id"] = c["id"] or f"call_{n}"
        if reasoning:
            msg["reasoning_content"] = reasoning
        if reasoning_details:
            msg["reasoning_details"] = reasoning_details
        return {"output": msg, "usage": self.usage(usage), "model": model,
                "status": "incomplete" if finish == "length" else "completed",
                "refusal": {"type": "refusal"} if refused or finish == "content_filter" else None,
                "incomplete_details": {"reason": "length"} if finish == "length" else None}

# ----------------------------------------------------------------------------------------------------------------- #
# Claude: adaptive thinking without block_binding (thinking blocks are kept with their signatures, and an edited
# transcript keeps them as it keeps reasoning items on GPT), the model's maximum output, harness notes as
# mid-conversation system messages, and prompt-cache breakpoints where the last requests ended. A response that a
# safety classifier stops ends the turn (agent.handle_refusal); it is never retried on another model.
MAX_TOKENS = 128000                    # max_output_tokens null = the model's maximum
CACHE_BREAKPOINTS = 4                  # the API's limit per request, the top-level automatic breakpoint included
# Models that take mid-conversation system messages; the others get harness notes as user text.
SYSTEM_MESSAGES = ("claude-opus-5-5", "claude-opus-5", "claude-opus-4-8", "claude-sonnet-5-5", "claude-haiku-5-5",
                   "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5", "claude-mythos")


def claude_name(model: Any) -> str:
    """The Claude model name inside a gateway's (my-gateway-claude-opus-5-5 -> claude-opus-5-5)."""
    name = str(model or "")
    i = name.find("claude-")
    return name[i:] if i >= 0 else name


def deployment(model: Any, accounts: Any) -> str:
    """The name a request carries for *model*. *accounts* (config "accounts") maps a gateway prefix to one account
    behind it; LiteLLM names that deployment <prefix without its dash>/<model>@<account>:
    {"gw-": "team-a"} sends gw-gpt-6-astra as gw/gpt-6-astra@team-a. Everything else (display, price,
    context window) keeps the configured name; a model under no listed prefix goes as it is."""
    name = str(model or "")
    for prefix, account in (accounts or {}).items() if isinstance(accounts, dict) else ():
        if prefix and account and name.startswith(prefix) and len(name) > len(prefix):
            return f"{prefix.rstrip('-')}/{name[len(prefix):]}@{account}"
    return name


def takes_system(model: str) -> bool:
    name = claude_name(model).lower()
    return name.startswith(SYSTEM_MESSAGES) or bool(
        re.match(r"^claude-(?:opus|sonnet|haiku|fable)-(?:[6-9]|\d{2,})", name)
    )


NO_ADAPTIVE_THINKING = ("claude-haiku-4-5", "claude-sonnet-4-5", "claude-opus-4-5", "claude-opus-4-1", "claude-opus-4-0",
                        "claude-sonnet-4-0", "claude-3")


def anthropic_client(api_key: str, base_url: str, max_retries: int = 0, timeout: float = 300) -> Any:
    """An SDK client. Loopback addresses (a local gateway, a test double) never go through a proxy: the SDK mounts the
    system proxy for every host, and unlike urllib it ignores the macOS proxy exception list, so 127.0.0.1 would be
    sent to the proxy. A mount of None is httpx's own "no proxy" rule (the same one NO_PROXY produces)."""
    import anthropic
    kwargs: dict[str, Any] = {"api_key": api_key, "base_url": base_url, "max_retries": max_retries, "timeout": timeout}
    if urllib.parse.urlsplit(base_url).hostname in ("127.0.0.1", "localhost", "::1"):
        kwargs["http_client"] = anthropic.DefaultHttpxClient(
            mounts={"all://127.0.0.1": None, "all://localhost": None, "all://[::1]": None})
    return anthropic.Anthropic(**kwargs)


class Anthropic:
    """Claude through the Messages API, using the official `anthropic` SDK. The transcript is the `messages` list
    (assistant turns are kept exactly as returned, thinking blocks and signatures included)."""

    name = ANTHROPIC
    api_base = "https://api.anthropic.com"
    api_key_env = "ANTHROPIC_API_KEY"
    image_part = "an image block"

    def user(self, parts: list[dict[str, Any]]) -> dict[str, Any]:
        content = []
        for p in parts:
            if p.get("type") == "input_image" and _data_url(str(p.get("image_url", ""))):
                media, data = _data_url(str(p["image_url"]))  # type: ignore[misc]
                content.append({"type": "image", "source": {"type": "base64", "media_type": media, "data": data}})
            else:
                content.append({"type": "text", "text": p.get("text", "")})
        return {"role": "user", "content": content}

    def note(self, text: str) -> dict[str, Any]:
        # A text block after the tool results, earlier copies left in place: append-only, so later thinking stays valid.
        return {"role": "user", "content": [{"type": "text", "text": text}]}

    def add_note(self, agent: Any, text: str) -> None:
        """A mid-conversation system message where the model takes one: only after a user message (one right after a
        system message is merged into it). Anywhere else the note is user text."""
        items = agent.items
        last = items[-1] if items else {}
        system = takes_system(agent.cfg["model"])
        if system and last.get("role") == "system" and isinstance(last.get("content"), str):
            last["content"] += "\n" + text
        elif system and last.get("role") == "user":
            items.append({"role": "system", "content": text})
        else:
            items.append(self.note(text))

    def pair_calls(self, items: list[dict[str, Any]], text: str) -> int:
        """Missing results go in a user message right after their assistant message (the API merges it with the user
        message that follows, so the tool_result blocks come first, as they must)."""
        missing = set(self.open_calls(items))
        added = 0
        i = 0
        while i < len(items):
            content = items[i].get("content")
            ids = [b.get("id") for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] \
                if items[i].get("role") == "assistant" and isinstance(content, list) else []
            blocks = [{"type": "tool_result", "tool_use_id": t, "content": text, "is_error": True}
                      for t in ids if t in missing]
            if blocks:
                items.insert(i + 1, {"role": "user", "content": blocks})
                added += len(blocks)
                i += 1
            i += 1
        return added

    @staticmethod
    def cache_points(ends: list[int], messages: list[dict[str, Any]]) -> list[int]:
        """Messages that get an explicit prompt-cache breakpoint: where each of the last three requests ended.

        The top-level automatic breakpoint caches every request whole, but a read only finds an entry written at an
        earlier breakpoint within about 20 blocks. When the transcript is edited near its end (the model swapping images
        in and out through transcript.json), the last request's entry no longer matches and the edit is usually
        further back than that, so the whole prefix would be written again at the cache-write price. A breakpoint
        where each earlier request ended leaves an entry from before the edit. Breakpoints already in the transcript
        count against the API's limit."""
        def cacheable(m: dict[str, Any]) -> bool:
            c = m.get("content")
            if m.get("role") not in ("user", "assistant") or not isinstance(c, list) or not c:
                return False
            last = c[-1]
            return (isinstance(last, dict) and last.get("type") not in ("thinking", "redacted_thinking")
                    and not (last.get("type") == "text" and not last.get("text")) and "cache_control" not in last)
        used = sum(1 for m in messages if isinstance(m.get("content"), list)
                   for b in m["content"] if isinstance(b, dict) and "cache_control" in b)
        points: list[int] = []
        for end in sorted(set(ends), reverse=True):
            if len(points) >= CACHE_BREAKPOINTS - 1 - used:
                break
            i = min(end - 1, len(messages) - 2)       # the final message has the automatic breakpoint
            while i >= 0 and not cacheable(messages[i]):
                i -= 1
            if i >= 0 and i not in points:
                points.append(i)
        return sorted(points)

    def tool_result(self, call_id: str, output: str) -> dict[str, Any]:
        return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": output}]}

    @staticmethod
    def clean_block(block: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in block.items() if v is not None}

    def digest(self, resp: dict[str, Any], keep_reasoning: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
        blocks = [self.clean_block(b) for b in resp.get("output") or []
                  if keep_reasoning or b.get("type") not in ("thinking", "redacted_thinking")]
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        calls = []
        cut = resp.get("stop_reason") in ("max_tokens", "refusal")
        for b in blocks:
            if b.get("type") == "tool_use":
                calls.append({"call_id": b.get("id"), "name": b.get("name"), "arguments": json.dumps(b.get("input")),
                              "invalid": "the response was cut off before this call was complete; it was not run"
                              if cut else None})
        return ([{"role": "assistant", "content": blocks}] if blocks else []), calls, text

    def open_calls(self, items: list[dict[str, Any]]) -> list[str]:
        answered = {b.get("tool_use_id") for i in items if i.get("role") == "user" and isinstance(i.get("content"), list)
                    for b in i["content"] if isinstance(b, dict) and b.get("type") == "tool_result"}
        return [b.get("id") for i in items if i.get("role") == "assistant" and isinstance(i.get("content"), list)
                for b in i["content"] if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("id") not in answered]

    def strip_images(self, items: list[dict[str, Any]]) -> int:
        removed = 0

        def clean(content: list[Any]) -> list[Any]:
            nonlocal removed
            out = []
            for b in content:
                if isinstance(b, dict) and b.get("type") == "image":
                    removed += 1
                    out.append({"type": "text", "text": IMAGE_REMOVED})
                elif isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    out.append({**b, "content": clean(b["content"])})
                else:
                    out.append(b)
            return out

        for it in items:
            if isinstance(it.get("content"), list):
                it["content"] = clean(it["content"])
        return removed

    def strip_reasoning(self, items: list[dict[str, Any]]) -> int:
        removed = 0
        for it in items:
            if it.get("role") == "assistant" and isinstance(it.get("content"), list):
                kept = [b for b in it["content"] if not (isinstance(b, dict) and b.get("type") in ("thinking", "redacted_thinking"))]
                removed += len(it["content"]) - len(kept)
                it["content"] = kept
        return removed

    @staticmethod
    def sendable(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """What of the transcript can go out; the transcript itself keeps everything. The API rejects a thinking block
        without its signature (a reply cut off mid-thinking), redacted thinking without data and an empty text block,
        and a message left with no content; any of them would fail every later request of the session."""
        def ok(b: Any) -> bool:
            if not isinstance(b, dict):
                return True
            kind = b.get("type")
            if kind == "thinking":
                return bool(b.get("signature"))
            if kind == "redacted_thinking":
                return bool(b.get("data"))
            if kind == "text":
                return bool(b.get("text"))
            return True
        out = []
        for m in items:
            c = m.get("content")
            if isinstance(c, list):
                kept = [b for b in c if ok(b)]
                if not kept:
                    continue
                m = m if len(kept) == len(c) else {**m, "content": kept}
            elif not c:
                continue
            out.append(m)
        return out

    def tools(self, specs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # Streamed requests: tool inputs (patches can be long) stream as generated; they are validated before running.
        return [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"],
                 "eager_input_streaming": True} for t in specs]

    def params(self, agent: Any) -> dict[str, Any]:
        cfg = agent.cfg
        model = cfg["model"]
        old = claude_name(model).startswith(NO_ADAPTIVE_THINKING)
        max_tokens = int(cfg.get("max_output_tokens") or (64000 if old else MAX_TOKENS))
        messages = self.sendable(agent.items)
        system = takes_system(model)
        # A system message must precede an assistant message or end the list. One that does not (the person's next
        # message, or an item the model appended to its transcript, follows it), and every one on a model that takes
        # none, goes as user text on the wire; the transcript keeps it as it is.
        messages = [dict(m, role="user") if m.get("role") == "system" and not (
            system and (i + 1 == len(messages) or messages[i + 1].get("role") == "assistant")) else m
            for i, m in enumerate(messages)]
        params: dict[str, Any] = {
            "model": deployment(model, cfg.get("accounts")), "max_tokens": max_tokens, "system": agent.prompt, "messages": messages,
            "tools": self.tools(agent.tools), "cache_control": {"type": "ephemeral"},
        }
        if not old:
            thinking: dict[str, Any] = {"type": "adaptive"}
            if cfg.get("reasoning_summary"):
                thinking["display"] = "summarized"
            params["thinking"] = thinking
            effort = str(cfg.get("reasoning_effort") or "medium")
            params["output_config"] = {"effort": effort}
        if not cfg.get("parallel_tool_calls", True):
            params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        return params

    def send(self, agent: Any, token: str | None, kind: str) -> dict[str, Any]:
        try:
            import anthropic
        except ImportError:
            raise HTTPStatusError(400, json.dumps({"error": {"message": "the Anthropic provider needs the anthropic "
                                                             "package: pip install anthropic"}})) from None
        if not token:
            raise HTTPStatusError(401, json.dumps({"error": {"type": "authentication_error", "message":
                                                             f"set {agent.cfg.get('api_key_env') or self.api_key_env}"}}))
        client = anthropic_client(token, str(agent.cfg.get("api_base") or self.api_base),
                                  timeout=response_timeout(agent))
        params = self.params(agent)
        points = self.cache_points(agent.request_ends, params["messages"])
        agent.sending(params, "messages", points)  # the SDK's own serialization may differ from json.dumps(params)
        wire = {**params, "messages": mark_cache_points(params["messages"], points)} if points else params
        try:
            with _SocketTracker(agent) as tracker:
                _hook_httpx_sockets(client, tracker)
                with client.beta.messages.stream(**wire) as stream:
                    agent._response_started = True
                    agent._resp = stream
                    try:
                        kinds: dict[int, str] = {}
                        for event in stream:
                            self.relay(agent, event, kinds)
                        msg = stream.get_final_message()
                    finally:
                        agent._resp = None
        except anthropic.APIStatusError as exc:
            body = json.dumps(exc.body) if isinstance(exc.body, (dict, list)) else str(exc.body or exc.message)
            raise HTTPStatusError(exc.status_code, body, _retry_after(getattr(exc.response, "headers", None))) from None
        except anthropic.APITimeoutError:
            agent._check_cancel()
            raise TimeoutError("the Anthropic API timed out") from None
        except anthropic.APIConnectionError as exc:
            agent._check_cancel()
            cause = f" ({exc.__cause__})" if exc.__cause__ else ""     # "Connection refused" is said only there
            raise ConnectionError(f"Anthropic API connection failed: {exc}{cause}") from None
        except Exception:
            agent._check_cancel()                 # a stream closed by cancel() surfaces as some transport error
            raise
        finally:
            try:
                client.close()
            except Exception:  # noqa: BLE001
                pass
        data = msg.to_dict()
        if not data.get("stop_reason"):
            # The SDK assembles whatever arrived: a stream cut before message_delta/message_stop (a dropped connection,
            # a proxy that closes cleanly on an upstream failure) yields a message with no stop reason, often a thinking
            # block without its signature. It is not a reply; retry rather than keep it.
            agent._check_cancel()
            raise StreamInterrupted("the stream ended before message_stop (no stop_reason)")
        agent.request_ends = (agent.request_ends + [len(params["messages"])])[-3:]
        u = data.get("usage") or {}
        read, written = int(u.get("cache_read_input_tokens") or 0), int(u.get("cache_creation_input_tokens") or 0)
        stop = data.get("stop_reason")
        details = {"reason": stop, **({"stop_details": data["stop_details"]} if data.get("stop_details") else {})}
        return {"output": data.get("content") or [], "model": data.get("model"), "stop_reason": stop,
                "status": "incomplete" if stop in ("max_tokens", "model_context_window_exceeded") else "completed",
                "incomplete_details": details if stop in ("max_tokens", "refusal", "model_context_window_exceeded")
                else None,
                "refusal": (data.get("stop_details") or {"type": "refusal"}) if stop == "refusal" else None,
                "input_transformations": data.get("input_transformations"),
                "usage": {"input_tokens": int(u.get("input_tokens") or 0) + read + written,
                          "input_tokens_details": {"cached_tokens": read, "cache_write_tokens": written},
                          "output_tokens": int(u.get("output_tokens") or 0),
                          "output_tokens_details": {"reasoning_tokens": 0}}}

    @staticmethod
    def relay(agent: Any, event: Any, kinds: dict[int, str]) -> None:
        """Pass streamed events on in the Responses event names the display understands."""
        t = getattr(event, "type", "")
        if t == "content_block_start":
            kinds[event.index] = event.content_block.type
            if event.content_block.type == "thinking":
                agent._on_stream("response.reasoning_summary_part.added", {})
        elif t == "content_block_delta":
            d = event.delta
            if d.type == "text_delta":
                agent._on_stream("response.output_text.delta", {"delta": d.text})
            elif d.type == "thinking_delta":
                agent._on_stream("response.reasoning_summary_text.delta", {"delta": d.thinking})
            else:
                agent._check_cancel()
        elif t == "content_block_stop":
            kind = kinds.get(event.index)
            agent._on_stream("response.reasoning_summary_part.done" if kind == "thinking"
                             else "response.output_item.done", {})
        elif t == "message_stop":
            agent._on_stream("response.completed", {})
        else:
            agent._check_cancel()


PROVIDERS = {RESPONSES: Responses, CHAT: Chat, ANTHROPIC: Anthropic}


# ---- switching APIs mid-session (/model across Responses, Anthropic Messages and Chat Completions) ----------------- #
FORMAT_NAMES = {RESPONSES: "OpenAI Responses", ANTHROPIC: "Anthropic Messages", CHAT: "Chat Completions"}
_OTHER_URL_IMAGE = "[harness] an image that was not inline data was left out when the transcript changed format"
_ANTHROPIC_TOOL_ID = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _anthropic_id(raw: Any, mapping: dict[str, str]) -> str:
    """Anthropic rejects tool_use IDs outside `^[a-zA-Z0-9_-]{1,64}$` (Responses IDs may have `|` or >64 chars)."""
    s = str(raw or "")
    if s in mapping:
        return mapping[s]
    if _ANTHROPIC_TOOL_ID.match(s) and s not in mapping.values():
        mapping[s] = s
        return s
    stem = re.sub(r"[^a-zA-Z0-9_-]", "_", s)[:48].strip("_") or "call"
    cand = f"{stem}_{hashlib.sha256(s.encode('utf-8')).hexdigest()[:12]}"[:64]
    mapping[s] = cand
    return cand


def _plain(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(str(p.get("text") or "") for p in content or []
                   if isinstance(p, dict) and p.get("type") in ("text", "input_text", "output_text"))


def _anthropic_parts(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    out: list[dict[str, Any]] = []
    for p in content or []:
        t = p.get("type") if isinstance(p, dict) else None
        if t in ("input_text", "output_text", "text") and p.get("text"):
            out.append({"type": "text", "text": p["text"]})
        elif t == "refusal" and p.get("refusal"):
            out.append({"type": "text", "text": p["refusal"]})
        elif t in ("input_image", "image_url"):
            raw_url = p.get("image_url")
            url = raw_url.get("url") if isinstance(raw_url, dict) else raw_url
            data = _data_url(str(url or ""))
            out.append({"type": "image", "source": {"type": "base64", "media_type": data[0], "data": data[1]}}
                       if data else {"type": "text", "text": _OTHER_URL_IMAGE})
    return out


def to_anthropic(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Responses transcript as Messages API messages. Encrypted reasoning only works for the model that wrote it,
    so it is left out; calls and their outputs become tool_use / tool_result blocks with valid IDs."""
    out: list[dict[str, Any]] = []
    id_map: dict[str, str] = {}

    def push(role: str, blocks: list[dict[str, Any]]) -> None:
        if not blocks:
            return
        if role == "assistant" and out and out[-1]["role"] == "assistant":
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for it in items:
        t, role = it.get("type"), it.get("role")
        if t == "function_call":
            try:
                inp = json.loads(it.get("arguments") or "{}")
            except ValueError:
                inp = {}
            push("assistant", [{"type": "tool_use", "id": _anthropic_id(it.get("call_id"), id_map),
                                "name": it.get("name"), "input": inp if isinstance(inp, dict) else {}}])
        elif t == "function_call_output":
            o = it.get("output")
            push("user", [{"type": "tool_result", "tool_use_id": _anthropic_id(it.get("call_id"), id_map),
                           "content": o if isinstance(o, str) else (_anthropic_parts(o) or "")}])
        elif t == "reasoning":
            continue
        elif role in ("developer", "system"):
            out.append({"role": "system", "content": _plain(it.get("content"))})
        elif role in ("user", "assistant"):
            push(role, _anthropic_parts(it.get("content")))
    return out


def _responses_parts(blocks: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for b in blocks:
        t = b.get("type") if isinstance(b, dict) else None
        if t in ("text", "input_text", "output_text") and b.get("text"):
            out.append({"type": "input_text", "text": b["text"]})
        elif t == "image":
            src = b.get("source") or {}
            out.append({"type": "input_image", "image_url": f"data:{src.get('media_type')};base64,{src.get('data')}"}
                       if src.get("type") == "base64" else {"type": "input_text", "text": _OTHER_URL_IMAGE})
        elif t == "image_url":
            raw_url = b.get("image_url")
            url = raw_url.get("url") if isinstance(raw_url, dict) else raw_url
            if url:
                out.append({"type": "input_image", "image_url": str(url)})
        elif t == "input_image" and b.get("image_url"):
            out.append({"type": "input_image", "image_url": str(b["image_url"])})
    return out


def to_responses(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Messages API transcript as Responses items. Thinking blocks only verify for the model that wrote them, so
    they are left out; an image inside a tool result follows the output as a user message."""
    out: list[dict[str, Any]] = []
    for it in items:
        role, c = it.get("role"), it.get("content")
        if role == "system":
            out.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": _plain(c)}]})
            continue
        blocks = [{"type": "text", "text": c}] if isinstance(c, str) else [b for b in c or [] if isinstance(b, dict)]
        if role == "assistant":
            texts: list[dict[str, Any]] = []
            for b in blocks:
                if b.get("type") == "text" and b.get("text"):
                    texts.append({"type": "output_text", "text": b["text"]})
                elif b.get("type") == "tool_use":
                    if texts:
                        out.append({"type": "message", "role": "assistant", "content": texts})
                        texts = []
                    out.append({"type": "function_call", "call_id": b.get("id"), "name": b.get("name"),
                                "arguments": json.dumps(b.get("input") or {})})
            if texts:
                out.append({"type": "message", "role": "assistant", "content": texts})
        elif role == "user":
            parts: list[dict[str, Any]] = []
            for b in blocks:
                if b.get("type") == "tool_result":
                    rc = b.get("content")
                    sub = _responses_parts(rc) if isinstance(rc, list) else []
                    text = _plain(rc) if isinstance(rc, list) else str(rc or "")
                    out.append({"type": "function_call_output", "call_id": b.get("tool_use_id"), "output": text})
                    images = [p for p in sub if p["type"] == "input_image"]
                    if images:
                        out.append({"type": "message", "role": "user", "content": images})
                else:
                    parts += _responses_parts([b])
            if parts:
                out.append({"type": "message", "role": "user", "content": parts})
    return out


def responses_to_chat(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Responses transcript as Chat Completions messages. Encrypted reasoning is dropped."""
    out: list[dict[str, Any]] = []
    chat = Chat()
    for it in items:
        t, role = it.get("type"), it.get("role")
        if t == "reasoning":
            continue
        if t == "function_call":
            call = {"id": it.get("call_id"), "type": "function",
                    "function": {"name": it.get("name") or "", "arguments": it.get("arguments") or "{}"}}
            if out and out[-1].get("role") == "assistant":
                out[-1].setdefault("tool_calls", []).append(call)
            else:
                out.append({"role": "assistant", "content": "", "tool_calls": [call]})
        elif t == "function_call_output":
            o = it.get("output")
            out.append({"role": "tool", "tool_call_id": it.get("call_id"),
                        "content": o if isinstance(o, str) else _plain(o)})
        elif role in ("developer", "system"):
            out.append(chat.note(_plain(it.get("content"))))
        elif role == "user":
            c = it.get("content")
            out.append({"role": "user", "content": c} if isinstance(c, str) else chat.user(_responses_parts(c or [])))
        elif role == "assistant":
            text = _plain(it.get("content"))
            if text:
                if out and out[-1].get("role") == "assistant" and not out[-1].get("tool_calls"):
                    out[-1]["content"] = (out[-1].get("content") or "") + text
                else:
                    out.append({"role": "assistant", "content": text})
    return out


def chat_to_responses(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A Chat Completions transcript as Responses items. Vendor-specific reasoning fields are left out."""
    out: list[dict[str, Any]] = []
    for it in items:
        role, c = it.get("role"), it.get("content")
        if role in ("system", "developer"):
            out.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": _plain(c)}]})
        elif role == "user":
            parts = [{"type": "input_text", "text": c}] if isinstance(c, str) else _responses_parts(c or [])
            if parts:
                out.append({"type": "message", "role": "user", "content": parts})
        elif role == "assistant":
            text = _plain(c)
            if text:
                out.append({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]})
            for tc in it.get("tool_calls") or []:
                fn = tc.get("function") or {}
                out.append({"type": "function_call", "call_id": tc.get("id"), "name": fn.get("name"),
                            "arguments": fn.get("arguments") or "{}"})
        elif role == "tool":
            out.append({"type": "function_call_output", "call_id": it.get("tool_call_id"),
                        "output": c if isinstance(c, str) else _plain(c)})
    return out


def convert(items: list[dict[str, Any]], src: str, dst: str) -> list[dict[str, Any]] | None:
    """*items* in the transcript format of *dst*, or None when *src* or *dst* is unknown."""
    if src == dst and src in PROVIDERS:
        return items
    to_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_responses, CHAT: chat_to_responses}.get(src)
    from_resp = {RESPONSES: lambda x: x, ANTHROPIC: to_anthropic, CHAT: responses_to_chat}.get(dst)
    return from_resp(to_resp(items)) if to_resp and from_resp else None

def get(name: str | None) -> Any:
    try:
        return PROVIDERS[name or RESPONSES]()
    except KeyError:
        raise ValueError(f"unknown provider {name!r}; choose one of {', '.join(PROVIDERS)}") from None


def api_key(env_name: str | None) -> str | None:
    """The key named *env_name*: from the environment, else the one saved under that name with `freehand login
    <provider>` (auth.json)."""
    if not env_name:
        return None
    if os.environ.get(env_name):
        return os.environ[env_name]
    try:
        return _auth.Store().api_keys().get(env_name)
    except Exception:  # noqa: BLE001  (a task container without a home directory: there is nothing saved to find)
        return None
