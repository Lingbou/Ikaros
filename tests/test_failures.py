"""A model call that fails, as the person meets it: a sentence that says who answered and what to do, not the
service's JSON; a failing service reported after minutes, not half an hour; and a reply cut short by a broken
connection not shown twice when it is tried again."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

import pytest

from fakes import load_runtime, make_session, meta, say, send_json, send_sse, stream_events
from freehand import cli, session
from test_runtime import serve


def failing(status, payload, hits, headers=None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            if isinstance(payload, bytes):
                self.send_response(status)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            else:
                send_json(self, status, payload, headers)
    return Handler


def run_against(tmp_path, handler, **config):
    server, url = serve(handler)
    try:
        h = make_session(tmp_path, url, **config)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        agent = mod.Agent(h)
        agent._sleep = lambda seconds: None        # the waits still count against the budget; the test need not wait
        rc = agent.run()
    finally:
        server.shutdown()
        server.server_close()
    return rc, meta(h)["finish_summary"]


@pytest.mark.parametrize("status, body, expected", [
    (401, {"error": {"message": "Incorrect API key provided: sk-te****1234.", "code": "invalid_api_key"}},
     ["did not accept the API key (HTTP 401): Incorrect API key provided", "$OPENAI_API_KEY", "freehand login"]),
    (402, {"error": {"message": "Add credits at https://example.com/credits", "code": 402}},
     ["no credit or quota left (HTTP 402): Add credits at https://example.com/credits"]),
    (403, [{"error": {"message": "User location is not supported.", "status": "FAILED_PRECONDITION"}}],
     ["refused the request (HTTP 403): User location is not supported."]),
    (404, {"error": {"message": "The model `x` does not exist.", "code": "model_not_found"}},
     ["does not know the model", "/model"]),
    # LiteLLM wraps the service's own body in its message, with blank lines and a note of its own
    (402, {"error": {"message": 'litellm.APIError: APIError: OpenAIException - {"error":{"message":"You have '
                                'exceeded your monthly quota","code":"quota_exceeded"}}\n\n\nLiteLLM: model group '
                                "'gw/gpt@x' failed with the error above. No fallback was attempted."}},
     ["no credit or quota left (HTTP 402): You have exceeded your monthly quota."]),
])
def test_a_rejected_call_is_told_in_words_with_the_services_own_message(tmp_path, status, body, expected):
    hits = []
    rc, summary = run_against(tmp_path, failing(status, body, hits))
    assert rc == 1 and len(hits) == 1
    assert summary.startswith("127.0.0.1 ")                    # who answered
    for words in expected:
        assert words in summary
    assert "{" not in summary                                   # the body itself stays in the trace


def test_a_failing_service_is_reported_once_the_retry_budget_is_spent(tmp_path):
    hits = []
    page = b"<html><head><title>502 Bad Gateway</title></head><body>nginx</body></html>"
    rc, summary = run_against(tmp_path, failing(502, page, hits), retry_budget_s=0.05)
    assert rc == 1 and len(hits) == 3
    assert summary.startswith("127.0.0.1 is failing (HTTP 502), still after retrying for")
    assert summary.endswith(": 502 Bad Gateway.")


def test_without_a_wait_budget_http_errors_still_have_a_retry_count(tmp_path):
    hits = []
    rc, _ = run_against(tmp_path, failing(503, {"error": {"message": "busy"}}, hits))
    assert rc == 1 and len(hits) == 5


def test_new_sessions_use_retry_counts_and_preserve_explicit_wait_caps(tmp_path):
    cfg = json.loads((session.create(tmp_path, interactive=True) / "config.json").read_text())
    assert cfg["retry_budget_s"] is session.RETRY_BUDGET_S is None
    session.save_setting("retry_budget_s", 30)
    assert json.loads((session.create(tmp_path, interactive=False) / "config.json").read_text())["retry_budget_s"] == 30


def test_no_answer_at_all_says_so_without_a_python_repr(tmp_path):
    rc, summary = run_against(tmp_path, failing(200, {}, []), api_base="http://127.0.0.1:9/v1", retry_budget_s=0.05)
    assert rc == 1
    assert summary.startswith("No answer from 127.0.0.1, still after retrying for")
    assert "connection was refused" in summary and "Error(" not in summary


def test_headless_errors_go_to_stderr_and_json_still_ends_with_a_result(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["-p", "hi", "--json"]) == 2                       # no credentials: nothing is sent
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["type"] == "result" and last["status"] == "error" and "OPENAI_API_KEY" in last["summary"]
    server, url = serve(failing(401, {"error": {"message": "bad key"}}, []))
    try:
        session.save_setting("api_base", url)
        monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
        assert cli.main(["-p", "hi"]) == 1
    finally:
        server.shutdown()
        server.server_close()
    out = capsys.readouterr()
    assert out.out == "" and "did not accept the API key (HTTP 401): bad key. Check" in out.err


def test_a_reply_cut_off_and_retried_is_on_the_screen_once(tmp_path):
    # The first stream breaks after part of the reply; the second brings the whole reply. The full screen takes
    # the first part back, so the person reads the reply once.
    from rich.console import Console
    from freehand import tui, ui
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            hits.append(1)
            reply = {"id": "r1", "status": "completed", "model": "fake",
                     "usage": {"input_tokens": 1, "output_tokens": 1},
                     "output": [say("Hello there, the first paragraph.\n\nAnd the second one.")]}
            events = list(stream_events(reply))
            send_sse(self, events[:-2] if len(hits) == 1 else events)

    server, url = serve(Handler)
    log = tui.ScreenLog()
    console = Console(file=log, force_terminal=True, width=80, highlight=False)
    logc = tui.LogConsole(console, log)
    renderer = ui.Renderer(console, live=True, draw_spinner=False)
    renderer.logc = logc
    try:
        h = make_session(tmp_path, url)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        agent = mod.Agent(h)
        agent.observer = renderer
        assert agent.run() == 0
        renderer.close_line()
    finally:
        server.shutdown()
        server.server_close()
    shown = "\n".join(log.lines)
    assert len(hits) == 2 and shown.count("Hello there") == 1
    assert renderer.retrying is None


def test_a_message_that_ends_with_a_link_gets_no_full_stop_after_it(tmp_path):
    body = {"error": {"message": "Add credits at https://example.com/credits"}}
    rc, summary = run_against(tmp_path, failing(402, body, []))
    assert summary.endswith("https://example.com/credits")
