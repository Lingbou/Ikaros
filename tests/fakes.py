"""Test helpers: a scripted Responses API and a session directory laid out the way container mode uses it."""
from __future__ import annotations

import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# shutdown() waits for this poll; idle fake servers must not add half a second to each test.
SERVER_POLL_INTERVAL = 0.02

PKG = Path(__file__).resolve().parents[1] / "src" / "freehand"
RUNTIME = PKG / "runtime"
PROMPT = PKG / "prompt.md"
TEST_PRICING = {"input": 1e-5, "cached_input": 1e-6, "output": 5e-5}


def load_runtime(session: Path):
    os.environ["FREEHAND_SESSION"] = str(session)
    spec = importlib.util.spec_from_file_location("freehand_runtime_under_test", RUNTIME / "agent.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["freehand_runtime_under_test"] = mod
    spec.loader.exec_module(mod)
    return mod


def send_json(handler, status, payload, headers=None):
    data = json.dumps(payload).encode()
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(data)))
    for k, v in (headers or {}).items():
        handler.send_header(k, v)
    handler.end_headers()
    handler.wfile.write(data)


def stream_events(resp):
    """The event sequence a streamed Responses call produces for *resp*. The final response.completed carries usage
    but an empty output list, so the client has to assemble the output from response.output_item.done."""
    yield {"type": "response.created", "response": {"id": resp["id"], "status": "in_progress", "output": []}}
    for i, item in enumerate(resp["output"]):
        yield {"type": "response.output_item.added", "output_index": i, "item": {**item, "status": "in_progress"}}
        if item.get("type") == "message":
            for part in item.get("content", []):
                yield {"type": "response.output_text.delta", "output_index": i, "delta": part.get("text", "")}
        yield {"type": "response.output_item.done", "output_index": i, "item": item}
    yield {"type": "response.completed", "response": {**resp, "output": []}}


def send_sse(handler, events, content_type="text/event-stream"):
    handler.send_response(200)
    if content_type:                      # the ChatGPT sign-in route sends no Content-Type at all
        handler.send_header("Content-Type", content_type)
    handler.end_headers()
    for ev in events:
        handler.wfile.write(f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode())
    handler.wfile.flush()


class FakeResponses:
    """Scripted Responses API: each entry is a list of output items (or a callable returning one) for one request.
    Streams server-sent events when the request asks for it, otherwise returns one JSON response."""

    def __init__(self, script):
        self.script = list(script)
        self.requests: list[dict] = []
        self.paths: list[str] = []
        self.headers: list[dict] = []
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n))
                srv.requests.append(body)
                srv.paths.append(self.path)
                srv.headers.append(dict(self.headers))
                k = len(srv.requests) - 1
                if k >= len(srv.script):
                    output = [say("script exhausted")]
                else:
                    output = srv.script[k](body) if callable(srv.script[k]) else srv.script[k]
                output = [{"type": "reasoning", "id": f"rs{k}", "summary": [], "encrypted_content": f"enc{k}"}] + list(output)
                resp = {"id": f"resp{k}", "status": "completed", "model": "fake", "output": output,
                        "usage": {"input_tokens": 1000 + k, "input_tokens_details": {"cached_tokens": 900},
                                  "output_tokens": 50, "output_tokens_details": {"reasoning_tokens": 20}}}
                if body.get("stream"):
                    send_sse(self, stream_events(resp))
                else:
                    send_json(self, 200, resp)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL},
                         daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def call(name, k, **args):
    return {"type": "function_call", "id": f"fc_{name}_{k}", "call_id": f"call_{name}_{k}", "name": name,
            "arguments": json.dumps(args)}


def say(text):
    return {"type": "message", "id": "msg1", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def make_session(tmp_path: Path, url: str, **config) -> Path:
    """A session dir as container mode lays it out: src/ (the runtime), prompt.md, task.md, config.json."""
    h = tmp_path / "session"
    work = tmp_path / "work"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copytree(RUNTIME, h / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(PROMPT, h / "prompt.md")
    (h / "task.md").write_text("Create hello.txt containing hello.\n")
    cfg = {"api_base": url, "model": "fake", "workdir": str(work), "bash_timeout_s": 20,
           "api_key_env": None, "pricing_per_token": TEST_PRICING}
    cfg.update(config)
    (h / "config.json").write_text(json.dumps(cfg))
    return h


def run_runner(h: Path, timeout=120) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(h / "src" / "run.sh")], env={**os.environ, "FREEHAND_SESSION": str(h)},
                          capture_output=True, text=True, timeout=timeout)


def expected_prompt(h: Path, image_part: str = "an input_image part") -> str:
    return PROMPT.read_text().replace("{transcript_path}", str(h / "transcript.json")).replace("{image_part}", image_part)


def transcript(h: Path):
    return json.loads((h / "transcript.json").read_text())["items"]


def meta(h: Path):
    return json.loads((h / ".state" / "meta.json").read_text())


def developer_texts(items):
    return [c.get("text", "") for i in items if i.get("role") == "developer" for c in i["content"]]


def fake_jwt(claims):
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


class FakeAuth:
    """OpenAI's sign-in endpoints as far as Freehand uses them: token (code exchange and refresh), OIDC discovery,
    revocation, and the plan's model list. Records every form it receives."""

    def __init__(self, scope="openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"):
        self.scope = scope
        self.forms: list[dict] = []
        self.revoked: list[dict] = []
        self.nonce = None                     # set by the test from the authorize URL
        self.client_id = "oaiapp_test"
        self.refresh_error = None             # e.g. "invalid_grant" to make refreshes fail terminally
        self.issued = 0
        srv = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/.well-known/openid-configuration":
                    send_json(self, 200, {"revocation_endpoint": srv.url + "/oauth/revoke"})
                elif self.path == "/v1/models":
                    send_json(self, 200, {"models": [
                        {"slug": "gpt-6.1-sol", "display_name": "GPT-6.1 Sol", "visibility": "list"},
                        {"slug": "internal-x", "display_name": "X", "visibility": "hide"}]})
                else:
                    send_json(self, 404, {"error": "not found"})

            def do_POST(self):
                form = {k: v[0] for k, v in urllib.parse.parse_qs(
                    self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()).items()}
                if self.path == "/oauth/revoke":
                    srv.revoked.append(form)
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                srv.forms.append(form)
                if form.get("grant_type") == "refresh_token" and srv.refresh_error:
                    send_json(self, 400, {"error": srv.refresh_error})
                    return
                srv.issued += 1
                send_json(self, 200, {
                    "access_token": f"access-{srv.issued}", "refresh_token": f"refresh-{srv.issued}",
                    "id_token": fake_jwt({"iss": srv.url, "aud": srv.client_id, "sub": "user-1",
                                          "email": "dev@example.com", "nonce": srv.nonce, "exp": time.time() + 3600}),
                    "token_type": "Bearer", "expires_in": 3600, "scope": srv.scope})

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": SERVER_POLL_INTERVAL},
                         daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def signed_in_store(home: Path, *, access="access-0", expires_in=3600.0, client_id="oaiapp_test", plan=True):
    """Write an auth.json for an already signed-in account."""
    home.mkdir(parents=True, exist_ok=True)
    record = {"subject": "user-1", "email": "dev@example.com", "client_id": client_id, "access_token": access,
              "refresh_token": "refresh-0", "expires_at": time.time() + expires_in, "plan_usage": plan,
              "scopes": ["chatgpt.tokens.use.direct"] if plan else []}
    (home / "auth.json").write_text(json.dumps({"active": "user-1", "accounts": {"user-1": record}}))
    return home / "auth.json"
