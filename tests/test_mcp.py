"""MCP servers reached from the command line, over both transports, against fake servers."""
from __future__ import annotations

import io
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from freehand import cli, mcp, session

STDIO_SERVER = r'''
import json, os, sys

def send(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()

print("starting up", file=sys.stderr)
for line in sys.stdin:
    m = json.loads(line)
    method, params = m.get("method"), m.get("params") or {}
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": params["protocolVersion"],
              "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}})
    elif method == "tools/list":
        if not params.get("cursor"):
            send({"jsonrpc": "2.0", "id": m["id"], "result": {"nextCursor": "page-2", "tools": [
                {"name": "echo", "description": "Say it back.\nSecond line.", "inputSchema": {
                    "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}]}})
        else:
            send({"jsonrpc": "2.0", "id": m["id"], "result": {"tools": [
                {"name": "fail", "description": "Always fails."}]}})
    elif method == "tools/call":
        send({"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "working"}})
        send({"jsonrpc": "2.0", "id": "srv-1", "method": "roots/list"})          # the server asks something itself
        answer = json.loads(sys.stdin.readline())
        args = params.get("arguments") or {}
        if params["name"] == "echo":
            text = f"{args.get('text')} | roots: {answer['error']['code']} | token: {os.environ.get('FAKE_TOKEN')}"
            send({"jsonrpc": "2.0", "id": m["id"], "result": {"content": [{"type": "text", "text": text}]}})
        elif params["name"] == "fail":
            send({"jsonrpc": "2.0", "id": m["id"], "result": {"isError": True, "content": [
                {"type": "text", "text": "it broke"}]}})
        else:
            send({"jsonrpc": "2.0", "id": m["id"], "error": {
                "code": -32602, "message": "Unknown tool: " + params["name"]}})
'''


@pytest.fixture()
def stdio_server(tmp_path, monkeypatch, capsys):
    script = tmp_path / "fake_mcp.py"
    script.write_text(STDIO_SERVER)
    monkeypatch.setenv("MY_SECRET", "secret-1")
    assert cli.main(["mcp", "add", "files", "--env", "FAKE_TOKEN=${MY_SECRET}", "--", sys.executable, str(script)]) == 0
    capsys.readouterr()
    return script


def test_a_server_is_added_listed_and_removed_in_config_json(stdio_server, capsys):
    spec = session.load_settings()["mcp_servers"]["files"]
    assert spec == {"command": sys.executable, "args": [str(stdio_server)], "env": {"FAKE_TOKEN": "${MY_SECRET}"}}
    assert cli.main(["mcp"]) == 0 and f"files  {sys.executable} {stdio_server}" in capsys.readouterr().out
    assert cli.main(["mcp", "add", "both", "--url", "http://x", "--", "cmd"]) == 2
    assert cli.main(["mcp", "add", "bad name", "--url", "http://x"]) == 2
    assert cli.main(["mcp", "remove", "files"]) == 0 and session.load_settings()["mcp_servers"] == {}
    assert cli.main(["mcp", "tools", "files"]) == 2 and "No MCP server is called 'files'" in capsys.readouterr().err


def test_tools_are_listed_and_called_over_standard_input_and_output(stdio_server, capsys, monkeypatch):
    assert cli.main(["mcp", "tools", "files"]) == 0
    assert capsys.readouterr().out == "echo  Say it back.\nfail  Always fails.\n"        # both pages
    assert cli.main(["mcp", "tools", "files", "echo"]) == 0
    out = capsys.readouterr().out
    assert "Second line." in out and '"required": [\n  "text"\n ]' in out
    assert cli.main(["mcp", "tools", "files", "nope"]) == 1 and "it has: echo, fail" in capsys.readouterr().err

    assert cli.main(["mcp", "call", "files", "echo", '{"text": "hi"}']) == 0
    # the server's notification is passed over, its own request is declined, its environment has the expanded value
    assert capsys.readouterr().out == "hi | roots: -32601 | token: secret-1\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"text": "from stdin"}'))
    assert cli.main(["mcp", "call", "files", "echo", "-"]) == 0 and "from stdin |" in capsys.readouterr().out
    assert cli.main(["mcp", "call", "files", "fail"]) == 1 and capsys.readouterr().out == "it broke\n"
    assert cli.main(["mcp", "call", "files", "nope"]) == 1 and "files: Unknown tool: nope" in capsys.readouterr().err
    assert cli.main(["mcp", "call", "files", "echo", "[1]"]) == 2
    assert cli.main(["mcp", "call", "files", "echo", "{not json"]) == 2


def test_a_server_that_does_not_start_or_dies_says_why(tmp_path, capsys):
    assert cli.main(["mcp", "add", "gone", "--", str(tmp_path / "no-such-command")]) == 0
    assert cli.main(["mcp", "tools", "gone"]) == 1 and "gone: could not start" in capsys.readouterr().err
    script = tmp_path / "dies.py"
    script.write_text("import sys\nprint('missing API key', file=sys.stderr)\nsys.exit(3)\n")
    assert cli.main(["mcp", "add", "dies", "--", sys.executable, str(script)]) == 0
    assert cli.main(["mcp", "tools", "dies"]) == 1
    err = capsys.readouterr().err
    assert "dies: the server stopped" in err and "missing API key" in err


def test_tools_are_listed_and_called_over_http_with_json_and_event_stream_answers(capsys, monkeypatch):
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def answer(self, status, body=b"", kind="application/json", extra=None):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            m = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"method": m.get("method"), "auth": self.headers.get("Authorization"),
                         "session": self.headers.get("Mcp-Session-Id"),
                         "version": self.headers.get("MCP-Protocol-Version")})
            if self.headers.get("Authorization") != "Bearer tok-9":
                self.answer(401, b'{"error": "no"}')
            elif m["method"] == "initialize":
                self.answer(200, json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {
                    "protocolVersion": "2025-03-26", "capabilities": {}}}).encode(), extra={"Mcp-Session-Id": "s-1"})
            elif "id" not in m:
                self.answer(202)
            elif m["method"] == "tools/list":
                self.answer(200, json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": {"tools": [
                    {"name": "search", "description": "Search the docs."}]}}).encode())
            else:
                events = [{"jsonrpc": "2.0", "method": "notifications/progress", "params": {"progress": 1}},
                          {"jsonrpc": "2.0", "id": m["id"], "result": {"content": [
                              {"type": "text", "text": "found: " + m["params"]["arguments"]["q"]}]}}]
                body = "".join(f"event: message\ndata: {json.dumps(e)}\n\n" for e in events).encode()
                self.answer(200, body, "text/event-stream")

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/mcp"
        assert cli.main(["mcp", "add", "docs", "--url", url, "--header", "Authorization=Bearer ${DOCS_TOKEN}"]) == 0
        assert cli.main(["mcp", "tools", "docs"]) == 1
        assert "docs: the server answered HTTP 401" in capsys.readouterr().err
        monkeypatch.setenv("DOCS_TOKEN", "tok-9")                 # read at each call, never stored
        assert cli.main(["mcp", "tools", "docs"]) == 0 and capsys.readouterr().out == "search  Search the docs.\n"
        assert cli.main(["mcp", "call", "docs", "search", '{"q": "sandbox"}']) == 0
        assert capsys.readouterr().out == "found: sandbox\n"
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert "tok-9" not in json.dumps(session.load_settings())
    last = seen[-1]
    assert last["method"] == "tools/call" and last["session"] == "s-1" and last["version"] == "2025-03-26"


def test_a_tool_s_image_is_saved_and_its_path_is_what_the_model_gets(tmp_path):
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    text = mcp.result_text({"content": [{"type": "text", "text": "a chart"},
                                        {"type": "image", "data": png, "mimeType": "image/png"}]}, save_dir=tmp_path)
    assert text == f"a chart\n[image (image/png) saved to {tmp_path / 'image-2.png'}]"
    assert (tmp_path / "image-2.png").read_bytes().startswith(b"\x89PNG")
    assert mcp.result_text({"content": [], "structuredContent": {"n": 1}}) == '{\n "n": 1\n}'


def test_a_session_is_told_the_servers_names_and_how_bash_reaches_them(tmp_path):
    assert "<mcp_servers>" not in session.context_block(tmp_path)             # none set up: nothing is added
    session.save_setting("mcp_servers", {"files": {"command": "x"}, "docs": {"url": "http://y"}, "broken": {}})
    block = session.context_block(tmp_path)
    assert "<mcp_servers>" in block and "\n- files\n- docs\n</mcp_servers>" in block and "broken" not in block
    assert f"`{session.own_command()} mcp call <server> <tool> '<JSON arguments>'`" in block
    assert "<mcp_servers>" in session.context_block(tmp_path, project=False)  # the person's own, whatever the folder


def test_the_model_reaches_a_server_with_a_command(stdio_server, tmp_path):
    from fakes import FakeResponses, call, say
    from freehand import control
    work = tmp_path / "work"
    work.mkdir()
    command = session.own_command() + """ mcp call files echo '{"text": "from the model"}'"""
    srv = FakeResponses([[call("bash", 1, command=command)], [say("Called it.")]])
    try:
        session.save_setting("api_base", srv.url)
        session.set_trust(work, True)
        d = session.create(work, interactive=True)
        ctl = control.Controller(d, work)
        assert ctl.send("use the echo tool") == "started"
        ctl.worker.join(60)
    finally:
        srv.close()
    first = srv.requests[0]["input"][0]["content"][0]["text"]
    assert "<mcp_servers>" in first and "\n- files\n" in first
    assert [t["name"] for t in srv.requests[0]["tools"]] == ["bash"]          # no tool was added
    output = next(i["output"] for i in srv.requests[1]["input"] if i.get("type") == "function_call_output")
    assert output.startswith("from the model | roots: -32601 | token: secret-1\n[exit 0")
