"""Streaming, prompt caching, plan-usage errors and credentials, against fake servers."""
from __future__ import annotations

import uuid
from http.server import BaseHTTPRequestHandler

import pytest

from fakes import (FakeAuth, FakeResponses, call, say, load_runtime, make_session, meta, send_json, send_sse,
                   signed_in_store, stream_events)
from test_runtime import serve


def finish_response(k=0):
    return {"id": f"r{k}", "status": "completed", "model": "fake",
            "output": [say("ok")], "usage": {"input_tokens": 10, "output_tokens": 1}}


def test_requests_stream_and_share_one_prompt_cache_key(tmp_path):
    srv = FakeResponses([[call("bash", 1, command="true")], [say("ok")]])
    try:
        h = make_session(tmp_path, srv.url)
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        srv.close()
    keys = {r["prompt_cache_key"] for r in srv.requests}
    assert all(r["stream"] is True for r in srv.requests)
    assert keys == {meta(h)["session_id"]} and meta(h)["auth"] == "none"
    affinity = {{k.lower(): v for k, v in hd.items()}.get("session_id") for hd in srv.headers}   # names are case-insensitive
    assert affinity == {str(uuid.UUID(meta(h)["session_id"]))}


def test_stream_off_and_cache_key_off_send_plain_requests(tmp_path):
    srv = FakeResponses([[say("ok")]])
    try:
        h = make_session(tmp_path, srv.url, stream=False, prompt_cache_key=False)
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        srv.close()
    assert srv.requests[0]["stream"] is False and "prompt_cache_key" not in srv.requests[0]
    assert "session_id" not in {k.lower() for k in srv.headers[0]}


def test_usage_limit_stops_without_retrying(tmp_path):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            send_json(self, 429, {"error": {"code": "subscription_sharing_usage_limit_exceeded",
                                            "message": "usage limit"}}, {"Retry-After": "0"})

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url)
        assert load_runtime(h).Agent(h).run() == 1
    finally:
        server.shutdown()
        server.server_close()
    assert len(hits) == 1
    m = meta(h)
    assert m["status"] == "stopped_usage_limit" and "chatgpt.com/settings/usage" in m["finish_summary"]


@pytest.mark.parametrize("code, retried", [("subscription_sharing_usage_unavailable", True),
                                           ("subscription_sharing_usage_limit_exceeded", False)])
def test_failure_inside_the_stream(tmp_path, code, retried):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            if len(hits) == 1:
                send_sse(self, [{"type": "response.created", "response": {"id": "r0"}},
                                {"type": "response.failed", "response": {"error": {"code": code, "message": "x"}}}])
            else:
                send_sse(self, stream_events(finish_response(1)))

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        rc = mod.Agent(h).run()
    finally:
        server.shutdown()
        server.server_close()
    if retried:
        assert rc == 0 and len(hits) == 2 and meta(h)["status"] == "done"
    else:
        assert rc == 1 and len(hits) == 1 and meta(h)["status"] == "stopped_usage_limit"


def test_a_stream_that_ends_early_is_retried(tmp_path):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            events = list(stream_events(finish_response(len(hits))))
            send_sse(self, events[:-1] if len(hits) == 1 else events)       # first stream misses response.completed

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        assert mod.Agent(h).run() == 0
    finally:
        server.shutdown()
        server.server_close()
    assert len(hits) == 2 and meta(h)["model_calls"] == 1


def test_chatgpt_sign_in_forces_streaming_and_drops_rejected_fields(tmp_path, isolated_home, monkeypatch):
    signed_in_store(isolated_home, access="plan-token")
    monkeypatch.setenv("OPENAI_API_KEY", "should-not-be-used")
    srv = FakeResponses([[say("ok")]])
    try:
        # auth "chatgpt": in "auto" only OpenAI's own address gets the sign-in, and this fake is not it
        h = make_session(tmp_path, srv.url, auth="chatgpt", api_key_env="OPENAI_API_KEY", stream=False,
                         max_output_tokens=500)
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        srv.close()
    req = srv.requests[0]
    assert srv.headers[0]["Authorization"] == "Bearer plan-token"
    assert req["stream"] is True and req["store"] is False and "max_output_tokens" not in req
    assert meta(h)["auth"] == "chatgpt"


def test_api_key_is_used_when_auto_finds_no_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEHAND_TEST_KEY", "key-1")
    srv = FakeResponses([[say("ok")]])
    try:
        h = make_session(tmp_path, srv.url, auth="auto", api_key_env="FREEHAND_TEST_KEY", max_output_tokens=500)
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        srv.close()
    assert srv.headers[0]["Authorization"] == "Bearer key-1" and srv.requests[0]["max_output_tokens"] == 500
    assert meta(h)["auth"] == "api_key"


def test_401_refreshes_the_sign_in_once_and_retries(tmp_path, isolated_home, monkeypatch):
    fake_auth = FakeAuth()
    monkeypatch.setenv("FREEHAND_AUTH_BASE", fake_auth.url)
    signed_in_store(isolated_home, access="stale-token")
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append(self.headers["Authorization"])
            if self.headers["Authorization"] == "Bearer stale-token":
                send_json(self, 401, {"detail": "token revoked"})
            else:
                send_sse(self, stream_events(finish_response()))

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url, auth="chatgpt")
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        server.shutdown()
        server.server_close()
        fake_auth.close()
    assert seen == ["Bearer stale-token", "Bearer access-1"]
    assert fake_auth.forms[0]["grant_type"] == "refresh_token"


def test_signed_out_run_stops_with_a_login_hint(tmp_path, isolated_home):
    srv = FakeResponses([[say("ok")]])
    try:
        h = make_session(tmp_path, srv.url, auth="chatgpt")
        assert load_runtime(h).Agent(h).run() == 1
    finally:
        srv.close()
    assert not srv.requests
    m = meta(h)
    assert m["status"] == "error" and "run `freehand login`" in m["finish_summary"]


def test_a_stream_without_content_type_is_read_as_a_stream(tmp_path):
    """Seen live on the ChatGPT sign-in route (2026-10-11): 200, no Content-Type header, an SSE body."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            send_sse(self, stream_events(finish_response()), content_type=None)

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url)
        assert load_runtime(h).Agent(h).run() == 0
    finally:
        server.shutdown()
        server.server_close()
    assert meta(h)["status"] == "done" and meta(h)["model_calls"] == 1


def test_an_unreadable_response_is_retried_once_then_reported(tmp_path):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            data = b"<html>not json</html>"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url, stream=False)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        assert mod.Agent(h).run() == 1
    finally:
        server.shutdown()
        server.server_close()
    assert len(hits) == 2
    assert meta(h)["status"] == "error" and "could not be parsed" in meta(h)["finish_summary"]


def test_an_https_request_reaches_the_network_on_every_python():
    # Every request to a real service is HTTPS. A closed local port must give a connection error, not a failure of
    # the handler itself (Python 3.12 removed what it once passed on: every HTTPS call failed there).
    import socket
    import urllib.error
    from freehand.runtime import providers
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    opener = providers._abortable_opener(providers._SocketTracker(None))
    with pytest.raises(urllib.error.URLError) as failed:
        opener.open(f"https://127.0.0.1:{port}/v1/responses", timeout=5)
    assert isinstance(failed.value.reason, ConnectionRefusedError)
