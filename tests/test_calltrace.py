"""The call trace: every request rebuilt byte for byte, every attempt's outcome, and what each context edit cut."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler

from fakes import load_runtime, make_session, say, send_json, send_sse, stream_events
from freehand.runtime import calltrace
from test_runtime import serve


def reply(k, output):
    return {"id": f"resp{k}", "status": "completed", "model": "fake",
            "output": [{"type": "reasoning", "id": f"rs{k}", "summary": [], "encrypted_content": f"enc{k}"}] + output,
            "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 10,
                      "output_tokens_details": {"reasoning_tokens": 5}}}


def test_requests_are_rebuilt_exactly_failures_kept_and_edits_name_what_they_cut(tmp_path):
    sent: list[bytes] = []
    edit = ("python3 -c \"import json,sys; p=sys.argv[1]; d=json.load(open(p)); d['items']=d['items'][:1]; "
            "json.dump(d, open(p, 'w'))\" ")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            sent.append(self.rfile.read(int(self.headers["Content-Length"])))
            k = len(sent)
            if k == 1:
                return send_json(self, 503, {"error": {"message": "overloaded, try again"}})
            if k in (2, 3):                                    # look around, then cut the transcript to its first item
                cmd = "echo hello" if k == 2 else edit + str(h / "transcript.json")
                out = [{"type": "function_call", "id": f"fc{k}", "call_id": f"c{k}", "name": "bash",
                        "arguments": json.dumps({"command": cmd})}]
            else:
                out = [say("done " + "很长" * 3000)]
            send_sse(self, stream_events(reply(k, out)))

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url)
        mod = load_runtime(h)
        mod.RETRY_DELAY_S = 0.01
        assert mod.Agent(h).run() == 0
    finally:
        server.shutdown()
        server.server_close()

    assert not [p for p in h.rglob("*.jsonl") if p.name in ("blobs.jsonl", "requests.jsonl")]   # not where the model looks
    r = calltrace.Reader(calltrace.trace_dir(h))
    assert sorted(r.requests) == [1, 2, 3, 4] and len(sent) == 4
    for n in r.requests:                                       # exactly the bytes that went over the wire
        assert r.check(n) and json.dumps(r.body(n)).encode() == sent[n - 1]
    first = r.responses[1][0]
    assert not first["ok"] and first["status"] == 503 and "overloaded" in first["error"]
    assert r.requests[2]["keep"] == r.requests[2]["items"] and r.requests[2]["add"] == []   # the retry: same list
    assert r.output(4)[1]["content"][0]["text"] == "done " + "很长" * 3000      # nothing cut
    journal = [json.loads(line) for line in (h / "log" / "journal.jsonl").read_text().splitlines()]
    (ed,) = r.edits
    assert ed["after"] == r.requests[4]["list"][:1] and len(ed["removed"]) > 3 and not ed["added"]
    assert all(x in r.blobs for x in ed["removed"])                                         # what was cut is kept
    assert next(e for e in journal if e["kind"] == "model_call")["request"] == 2


def test_the_trace_command_lists_rebuilds_and_verifies(tmp_path, monkeypatch, capsys):
    from freehand import cli, session
    from freehand.runtime.agent import Agent
    from fakes import FakeResponses, call
    srv = FakeResponses([[call("bash", 1, command="echo hi")], [say("ok")]])
    try:
        session.save_setting("api_base", srv.url)
        d = session.create(tmp_path, interactive=True)
        a = Agent(d)
        a.start()
        a.submit("say hi")
    finally:
        srv.close()
    assert cli.main(["trace", d.name]) == 0
    out = capsys.readouterr().out
    assert "2 requests (0 failed)" in out and "ok · 1,000 in" in out
    assert calltrace.trace_dir(d) == session.sessions_dir().parent / "trace" / d.name and not (d / "log" / "trace").exists()
    assert cli.main(["trace", d.name, "--verify"]) == 0 and "2 of 2 requests rebuild exactly" in capsys.readouterr().out
    assert cli.main(["trace", d.name, "--request", "2"]) == 0
    assert json.loads(capsys.readouterr().out) == srv.requests[1]


def test_removing_a_session_removes_its_trace(tmp_path):
    from freehand import cli, session
    d = session.create(tmp_path, interactive=True)
    calltrace.Trace(calltrace.trace_dir(d)).put({"x": 1})
    assert cli.main(["sessions", "rm", d.name, "-y"]) == 0
    assert not d.exists() and not calltrace.trace_dir(d).exists()
