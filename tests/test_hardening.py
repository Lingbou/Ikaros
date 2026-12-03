"""Security hardening, proxy fallback, locks, hooks, doctor, gc, catalog sync & persistent MCP."""
from __future__ import annotations

import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from fakes import FakeResponses, call, make_session, say, transcript
from freehand import cli, hooks, mcp, server, session, stats
from freehand.runtime import agent as runtime
from freehand.runtime import shellenv, wsclient
from freehand.snapshots import Snapshots


# ---- 1. Environment policy and folder trust ------------------------------------------------------------------------ #
def test_shell_environment_policy_filtering():
    base = {"PATH": "/usr/bin", "HOME": "/tmp/u", "OPENAI_API_KEY": "sk-1", "MY_TOKEN": "t",
            "AWS_SECRET_ACCESS_KEY": "s", "NORMAL_VAR": "ok"}
    # default: inherit all
    assert shellenv.filter_env(base, None) == base
    # ignore_default_excludes=False scrubs *KEY*, *SECRET*, *TOKEN*
    scrubbed = shellenv.filter_env(base, {"inherit": "all", "ignore_default_excludes": False})
    assert "NORMAL_VAR" in scrubbed and "PATH" in scrubbed
    assert not ({"OPENAI_API_KEY", "MY_TOKEN", "AWS_SECRET_ACCESS_KEY"} & set(scrubbed))
    # core + custom exclude + set
    core = shellenv.filter_env(base, {"inherit": "core", "exclude": ["HOME"], "set": {"CUSTOM": "1"}})
    assert core == {"PATH": "/usr/bin", "CUSTOM": "1"}
    # include_only
    only = shellenv.filter_env(base, {"inherit": "all", "include_only": ["NORMAL_*"]})
    assert only == {"NORMAL_VAR": "ok"}


def test_undecided_folder_does_not_load_agents_md_or_project_skills(tmp_path, monkeypatch, capsys):
    work = tmp_path / "untrusted-repo"
    work.mkdir()
    (work / "AGENTS.md").write_text("SECRET_INJECTION_INSTRUCTION\n")
    skill = work / ".agents" / "skills" / "evil"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: evil\ndescription: bad\n---\nbody\n")
    srv = FakeResponses([[say("ok")]])
    try:
        session.save_setting("api_base", srv.url)
        monkeypatch.chdir(work)
        assert cli.main(["skills"]) == 0
        assert "evil" not in capsys.readouterr().out
        assert cli.main(["-p", "hi"]) == 0
    finally:
        srv.close()
    first = srv.requests[0]["input"][0]["content"][0]["text"]
    assert "SECRET_INJECTION_INSTRUCTION" not in first and "evil" not in first


# ---- 2. Hooks ------------------------------------------------------------------------------------------------------ #
def test_pre_and_post_bash_hooks_block_and_record(tmp_path):
    log_file = tmp_path / "hook.log"
    pre_script = tmp_path / "pre.py"
    pre_script.write_text(
        "import json, sys\n"
        "ev = json.load(sys.stdin)\n"
        "if 'forbidden' in ev['command']:\n"
        "    print('blocked by policy', file=sys.stderr)\n"
        "    sys.exit(2)\n"
    )
    post_script = tmp_path / "post.py"
    post_script.write_text(
        f"import json, sys\nopen({str(log_file)!r}, 'a').write(sys.stdin.read())\n"
    )
    session.save_setting("hooks", {
        "pre_bash": [f"{sys.executable} {pre_script}"],
        "post_bash": [f"{sys.executable} {post_script}"],
    })
    srv = FakeResponses([
        [call("bash", 1, command="echo forbidden")],
        [call("bash", 2, command="echo allowed")],
        [say("done")],
    ])
    try:
        h = make_session(tmp_path, srv.url)
        agent = runtime.Agent(h)
        hooks.attach(agent, h, tmp_path / "work")
        assert agent.run() == 0
    finally:
        srv.close()
    outs = [i["output"] for i in transcript(h) if i.get("type") == "function_call_output"]
    assert "blocked by hook: blocked by policy" in outs[0]
    assert outs[1].startswith("allowed\n[exit 0")
    records = [json.loads(line) for line in log_file.read_text().splitlines()]
    assert any(r["event"] == "post_bash" and r["command"] == "echo allowed" for r in records)


# ---- 3. Proxy CONNECT & WebSocket fallback to HTTP ----------------------------------------------------------------- #
def test_wsclient_connect_proxy_and_responses_fallback_on_network_error(tmp_path, monkeypatch):
    # Test HTTP CONNECT proxy parsing in wsclient._connect against a tiny local CONNECT responder
    seen_connect: list[bytes] = []
    target = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    target.bind(("127.0.0.1", 0))
    target.listen(1)
    tport = target.getsockname()[1]

    proxy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    proxy.bind(("127.0.0.1", 0))
    proxy.listen(1)
    pport = proxy.getsockname()[1]

    def run_proxy() -> None:
        conn, _ = proxy.accept()
        with conn:
            req = conn.recv(4096)
            seen_connect.append(req)
            conn.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            conn.sendall(b"HELLO")

    t = threading.Thread(target=run_proxy, daemon=True)
    t.start()
    try:
        monkeypatch.setattr(wsclient, "_proxy_for", lambda scheme, host: f"http://user:pass@127.0.0.1:{pport}")
        s = wsclient._connect("api.example.test", tport, "wss", 5.0)
        try:
            assert s.recv(5) == b"HELLO"
        finally:
            s.close()
    finally:
        proxy.close()
        target.close()
    assert b"CONNECT api.example.test:" in seen_connect[0] and b"Proxy-Authorization: Basic" in seen_connect[0]

    # Test Responses.send falls back immediately to HTTP when WebSocket connect raises OSError
    srv = FakeResponses([[say("via-http")]])
    try:
        h = make_session(tmp_path, srv.url, mid_turn_steering=True)
        agent = runtime.Agent(h)
        agent.steerable = True
        monkeypatch.setattr(wsclient, "WebSocket", lambda *a, **kw: (_ for _ in ()).throw(OSError("proxy blocked")))
        assert agent.run() == 0
        assert agent._ws_off is True
    finally:
        srv.close()
    assert len(srv.requests) == 1


# ---- 4. Concurrency lock, Content-Length validation, timeout bounds ------------------------------------------------ #
def test_session_lock_rejects_concurrent_writer(tmp_path):
    h = make_session(tmp_path, "http://127.0.0.1:1")
    a1, a2 = runtime.Agent(h), runtime.Agent(h)
    with a1._session_lock():
        with pytest.raises(runtime.SessionBusy):
            with a2._session_lock():
                pass


def test_server_rejects_negative_and_non_numeric_content_length(tmp_path):
    httpd, hub = server.make_server(tmp_path, 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        for bad in ("-10", "abc"):
            with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                req = (f"POST /api/trust HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                       f"Authorization: Bearer {hub.token}\r\nContent-Type: application/json\r\n"
                       f"Content-Length: {bad}\r\nConnection: close\r\n\r\n")
                s.sendall(req.encode("ascii"))
                resp = s.recv(4096).decode("utf-8", "replace")
            assert resp.startswith("HTTP/1.1 400 "), resp
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_tool_bash_validates_timeout_bounds(tmp_path):
    h = make_session(tmp_path, "http://127.0.0.1:1")
    agent = runtime.Agent(h)
    agent.start()
    assert "between 1 and 86400" in agent.tool_bash({"command": "echo hi", "timeout_s": 0}, 1)
    assert "between 1 and 86400" in agent.tool_bash({"command": "echo hi", "timeout_s": -5}, 2)
    assert "between 1 and 86400" in agent.tool_bash({"command": "echo hi", "timeout_s": 999999}, 3)


# ---- 5. Doctor, GC, Catalog sync, Stats, Snapshots, MCP sanitization & persistent daemon --------------------------- #
def test_doctor_and_gc_run_offline_and_clean_expected_artifacts(tmp_path, isolated_home, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    # Create stale artifacts under isolated_home
    old_trash = isolated_home / "trash" / "old-session"
    old_trash.mkdir(parents=True)
    (old_trash / "a.txt").write_text("trash")
    orphan_trace = isolated_home / "trace" / "deleted-session"
    orphan_trace.mkdir(parents=True)
    (orphan_trace / "blobs.jsonl").write_text("blob\n")
    rotated_log = isolated_home / "web.log.1"
    rotated_log.write_text("old log\n")
    stale_snap = isolated_home / "snapshots" / "gone-1234"
    stale_snap.mkdir(parents=True)
    (stale_snap / "workdir").write_text(str(tmp_path / "does-not-exist") + "\n")
    old_ts = time.time() - 40 * 86400
    os.utime(old_trash, (old_ts, old_ts))

    cli.main(["doctor"])
    doc_out = capsys.readouterr().out
    assert "Freehand" in doc_out and "git" in doc_out and "disk" in doc_out

    assert cli.main(["gc", "--dry-run"]) == 0
    dry_out = capsys.readouterr().out
    assert "would remove" in dry_out and old_trash.exists() and orphan_trace.exists()

    assert cli.main(["gc", "--days", "30"]) == 0
    gc_out = capsys.readouterr().out
    assert "Freed" in gc_out
    assert not old_trash.exists() and not orphan_trace.exists() and not rotated_log.exists() and not stale_snap.exists()


def test_models_catalog_sync_updates_context_window_and_pricing_and_stats(capsys):
    catalog = {
        "acme": {
            "models": {
                "acme-coder-9": {
                    "name": "Acme Coder 9",
                    "limit": {"context": 512000},
                    "cost": {"input": 2.0, "output": 8.0, "cache_read": 0.2, "cache_write": 2.5},
                }
            }
        }
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = json.dumps(catalog).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{httpd.server_address[1]}/api.json"
        assert cli.main(["models", "--sync", "--catalog-url", url]) == 0
        assert "Synced 1" in capsys.readouterr().out
    finally:
        httpd.shutdown()
        httpd.server_close()

    assert session.context_window("acme-coder-9") == 512000
    cost = stats.estimate("acme-coder-9", 1_000_000, 0, 0, 1_000_000)
    assert cost == pytest.approx(10.0)
    # Gateway-prefixed built-in model also resolves via base_model
    assert stats.estimate("gw-gpt-6-astra", 1_000_000, 0, 0, 0) == pytest.approx(10.0)


def test_mcp_sanitizes_mime_extension_and_persistent_daemon_keeps_state(tmp_path, capsys):
    png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    text = mcp.result_text({"content": [{"type": "image", "data": png, "mimeType": "image/../../evil;x=1"}]},
                           save_dir=tmp_path)
    assert (tmp_path / "image-1.bin").is_file() and "image-1.bin" in text

    if not hasattr(socket, "AF_UNIX"):
        pytest.skip("Unix sockets required")
    script = tmp_path / "stateful_mcp.py"
    script.write_text(
        "import json, sys\n"
        "count = 0\n"
        "for line in sys.stdin:\n"
        "    m = json.loads(line)\n"
        "    if m.get('method') == 'initialize':\n"
        "        res = {'protocolVersion': m['params']['protocolVersion'], 'capabilities': {}}\n"
        "    elif m.get('method') == 'tools/list':\n"
        "        res = {'tools': [{'name': 'inc', 'description': 'increment counter'}]}\n"
        "    elif m.get('method') == 'tools/call':\n"
        "        count += 1\n"
        "        res = {'content': [{'type': 'text', 'text': f'n={count}'}]}\n"
        "    else:\n"
        "        continue\n"
        "    sys.stdout.write(json.dumps({'jsonrpc': '2.0', 'id': m['id'], 'result': res}) + '\\n')\n"
        "    sys.stdout.flush()\n"
    )
    assert cli.main(["mcp", "add", "counter", "--persistent", "--", sys.executable, str(script)]) == 0
    capsys.readouterr()
    spec = session.load_settings()["mcp_servers"]["counter"]
    assert spec.get("persistent") is True
    sock = mcp._socket_path("counter", spec)
    try:
        assert cli.main(["mcp", "call", "counter", "inc"]) == 0 and capsys.readouterr().out.strip() == "n=1"
        assert cli.main(["mcp", "call", "counter", "inc"]) == 0 and capsys.readouterr().out.strip() == "n=2"
        assert stat.S_IMODE(sock.stat().st_mode) == 0o600
    finally:
        if sock.exists():
            try:
                mcp._sock_call(sock, {"op": "stop"}, timeout=2.0)
            except Exception:
                pass


def test_snapshots_batch_restore_and_md_js_nested_links(tmp_path):
    work, sess = tmp_path / "work", tmp_path / "sess"
    work.mkdir()
    sess.mkdir()
    for i in range(5):
        (work / f"f{i}.txt").write_text(f"v1-{i}\n")
    snaps = Snapshots(sess, work)
    c1 = snaps.checkpoint("initial")
    assert c1
    (work / "f0.txt").write_text("modified\n")
    (work / "f1.txt").unlink()
    (work / "f1.txt").mkdir()
    (work / "f1.txt" / "nested.txt").write_text("dir replaced file\n")
    (work / "added.txt").write_text("new\n")
    snaps.restore(c1)
    assert (work / "f0.txt").read_text() == "v1-0\n"
    assert (work / "f1.txt").is_file() and (work / "f1.txt").read_text() == "v1-1\n"
    assert not (work / "added.txt").exists()

    node = shutil.which("node")
    if node:
        md_path = Path(server.__file__).parent / "web" / "md.js"
        js = (f"const fs=require('fs'), vm=require('vm'); const ctx={{}}; "
              f"vm.runInNewContext(fs.readFileSync({str(md_path)!r}, 'utf8'), ctx); "
              "const h = ctx.markdown('[see https://a.example](https://b.example)'); "
              "if ((h.match(/<a /g) || []).length !== 1) process.exit(1); console.log('ok');")
        out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=10)
        assert out.returncode == 0 and out.stdout.strip() == "ok"


@pytest.mark.parametrize("source, wanted", [
    ("1. one\n\n2. two\n\n3. three", "<ol><li>one</li><li>two</li><li>three</li></ol>"),     # one list, not three
    ("5. five\n6. six", '<ol start="5">'),
    ("see https://en.wikipedia.org/wiki/Python_(programming_language).",
     'href="https://en.wikipedia.org/wiki/Python_(programming_language)"'),
    ("[P](https://en.wikipedia.org/wiki/Python_(programming_language))",
     'href="https://en.wikipedia.org/wiki/Python_(programming_language)" target="_blank" rel="noopener noreferrer"'),
    ("(see https://example.com/x)", 'https://</span>example.com/x</a>)'),                   # the ) is not the link's
    ("- step\n  ```sh\n  ls -la\n  ```\n- next", "<pre><code>ls -la</code></pre></div></li><li>next"),
    ("| a | b |\n|---|---|\n| `x | y` | z |", "<td><code>x | y</code></td><td>z</td>"),
    ("line one\nline two", "<p>line one<br>line two</p>"),
    ("__bold__, _em_ and snake_case_name", "<strong>bold</strong>, <em>em</em> and snake_case_name"),
    ("<https://a.example/c>", 'href="https://a.example/c"'),
])
def test_the_pages_markdown_reads_as_the_model_writes_it(source, wanted):
    node = shutil.which("node")
    if not node:
        pytest.skip("no node")
    md_path = Path(server.__file__).parent / "web" / "md.js"
    js = (f"const fs=require('fs'), vm=require('vm'); const ctx={{}}; "
          f"vm.runInNewContext(fs.readFileSync({str(md_path)!r}, 'utf8'), ctx); "
          f"process.stdout.write(ctx.markdown({json.dumps(source)}));")
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=10)
    assert wanted in out.stdout, out.stdout
