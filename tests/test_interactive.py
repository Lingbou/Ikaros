"""Interactive sessions: turns that end on a reply, interrupts, sessions on disk, the display and the REPL."""
from __future__ import annotations

import io
import json
import os
import signal
import subprocess
import threading
import time

import pytest
from prompt_toolkit.key_binding import KeyPress
from prompt_toolkit.keys import Keys
from rich.console import Console

from fakes import FakeResponses, call, developer_texts, load_runtime, make_session, say, transcript
from repl_driver import Driver, wait_until
from freehand import cli, session, ui
from freehand.runtime import agent as runtime, progress


# ---- turns ------------------------------------------------------------------------------------------------------------ #
def test_a_reply_without_tools_ends_the_turn_and_the_next_message_continues(tmp_path):
    srv = FakeResponses([[say("Hi! What should I do?")],
                         [call("bash", 2, command="echo hello > hello.txt")], [say("Created hello.txt.")]])
    try:
        h = make_session(tmp_path, srv.url, max_turns=None)
        agent = load_runtime(h).Agent(h)
        agent.start()
        assert agent.submit("hello") == ("replied", "Hi! What should I do?")
        assert agent.submit("create hello.txt") == ("replied", "Created hello.txt.")
    finally:
        srv.close()
    assert (tmp_path / "work" / "hello.txt").read_text() == "hello\n"
    users = [i for i in transcript(h) if i.get("role") == "user"]
    assert [u["content"][0]["text"] for u in users] == ["hello", "create hello.txt"]
    assert not any("no tool was called" in t for t in developer_texts(srv.requests[1]["input"]))
    assert json.loads((h / ".state" / "meta.json").read_text())["status"] == "idle"


def test_a_session_open_in_two_processes_takes_up_the_others_turns_and_counts(tmp_path):
    # The terminal (/resume) and the browser on one session: each turn of one is in the other's next request, is not
    # reported as the person editing the context, and neither process writes its stale counts over the other's.
    srv = FakeResponses([[say("Hi.")], [say("noted")], [say("BANANA")], [say("again")]])
    try:
        h = make_session(tmp_path, srv.url, max_turns=None)
        mod = load_runtime(h)
        web, term = mod.Agent(h), mod.Agent(h)
        web.start()
        web.submit("hello")
        term.start()
        term.submit("Remember the word BANANA.")
        assert web.submit("Which word?") == ("replied", "BANANA")
        assert term.submit("And now?") == ("replied", "again")
    finally:
        srv.close()
    sent = json.dumps(srv.requests[2]["input"])
    assert "Remember the word BANANA." in sent and "edited transcript.json" not in sent
    assert '"transcript_edit"' not in (h / "log" / "journal.jsonl").read_text()
    meta = json.loads((h / ".state" / "meta.json").read_text())
    assert meta["model_calls"] == 4
    users = [i["content"][0]["text"] for i in transcript(h) if i.get("role") == "user"]
    assert users == ["hello", "Remember the word BANANA.", "Which word?", "And now?"]


def test_finish_is_not_a_tool_and_a_reply_ends_the_turn(tmp_path):
    srv = FakeResponses([[call("finish", 1, summary="all done")], [say("all done")]])
    try:
        h = make_session(tmp_path, srv.url)
        agent = load_runtime(h).Agent(h)
        agent.start()
        assert agent.submit("go") == ("replied", "all done")
    finally:
        srv.close()
    assert [t["name"] for t in srv.requests[0]["tools"]] == ["bash"]
    outs = [i["output"] for i in transcript(h) if i.get("type") == "function_call_output"]
    assert outs == ["unknown tool finish"]


def test_an_interrupt_closes_open_tool_calls_and_tells_the_model(tmp_path):
    srv = FakeResponses([[call("bash", 1, command="echo one"), call("bash", 2, command="echo two")], [say("ok")]])

    def ctrl_c_on_second_tool(kind, data):
        if kind == "tool_start" and data["args"].get("command") == "echo two":
            raise KeyboardInterrupt

    try:
        h = make_session(tmp_path, srv.url)
        agent = load_runtime(h).Agent(h)
        agent.start()
        agent.observer = ctrl_c_on_second_tool
        with pytest.raises(KeyboardInterrupt):
            agent.submit("run two commands")
        agent.interrupted()
        agent.observer = None
        assert agent.submit("never mind") == ("replied", "ok")
    finally:
        srv.close()
    sent = srv.requests[1]["input"]
    calls = {i["call_id"] for i in sent if i.get("type") == "function_call"}
    outputs = {i["call_id"]: i["output"] for i in sent if i.get("type") == "function_call_output"}
    assert calls == set(outputs) and "interrupted by the user" in outputs["call_bash_2"]
    assert any("interrupted your previous turn" in t for t in developer_texts(sent))


def test_ctrl_c_during_a_command_kills_its_process_group(tmp_path):
    srv = FakeResponses([[call("bash", 1, command="echo $$ > pid; sleep 30")]])
    try:
        h = make_session(tmp_path, srv.url)
        agent = load_runtime(h).Agent(h)
        agent.start()
        threading.Timer(1.5, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
        with pytest.raises(KeyboardInterrupt):
            agent.submit("sleep")
    finally:
        srv.close()
    pid = int((tmp_path / "work" / "pid").read_text())
    time.sleep(0.2)
    alive = subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode == 0
    assert not alive


def test_reasoning_items_rejected_after_a_model_switch_are_dropped(tmp_path):
    from http.server import BaseHTTPRequestHandler

    from fakes import send_json
    from test_runtime import serve
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(body)
            if any(i.get("type") == "reasoning" for i in body["input"]):
                send_json(self, 400, {"error": {"message": "The encrypted content could not be verified.",
                                                "param": "input", "code": "invalid_encrypted_content"}})
            else:
                send_json(self, 200, {"id": "r", "status": "completed", "output": [say("fine")],
                                      "usage": {"input_tokens": 10, "output_tokens": 1}})

    server, url = serve(Handler)
    try:
        h = make_session(tmp_path, url, stream=False)
        agent = load_runtime(h).Agent(h)
        agent.start()
        agent.items.append({"type": "reasoning", "id": "rs_old", "summary": [], "encrypted_content": "from-another-model"})
        assert agent.submit("hi") == ("replied", "fine")
    finally:
        server.shutdown()
        server.server_close()
    assert len(requests) == 2 and not any(i.get("type") == "reasoning" for i in transcript(h))


def test_bash_tool_names_the_real_account(tmp_path):
    mod = load_runtime(tmp_path / "s")
    assert "as root in the workdir" in mod.TOOLS[0]["description"]
    agent = mod.Agent(tmp_path / "s")
    import getpass
    assert f"as {getpass.getuser()} in the workdir" in agent.tools[0]["description"]


# ---- sessions --------------------------------------------------------------------------------------------------------- #
def test_interactive_session_layout_and_user_settings(tmp_path):
    session.save_setting("model", "gpt-6.1-sol")
    session.save_setting("reasoning_effort", "medium")
    d = session.create(tmp_path, interactive=True)
    cfg = json.loads((d / "config.json").read_text())
    assert cfg["workdir"] == str(tmp_path) and cfg["model"] == "gpt-6.1-sol" and cfg["reasoning_effort"] == "medium"
    assert cfg["max_turns"] is None and cfg["reasoning_summary"] == "auto"
    # The terminal interface and headless runs get the paper's prompt; only web and desktop sessions, which render
    # Markdown images, are told how to show one.
    assert "## Displaying images" not in session.PROMPT.read_text()
    assert (d / "prompt.md").read_text() == session.PROMPT.read_text() + session.INTERACTIVE_NOTE
    web = session.create(tmp_path, interactive=True, web=True)
    assert (web / "prompt.md").read_text() == (session.PROMPT.read_text() + session.DISPLAY_NOTE
                                               + session.INTERACTIVE_NOTE)
    headless = session.create(tmp_path, interactive=False)
    assert (headless / "prompt.md").read_text() == session.PROMPT.read_text()
    assert "max_turns" not in json.loads((headless / "config.json").read_text())


def test_project_instructions_from_repo_root_down_to_cwd(tmp_path):
    repo = tmp_path / "repo"
    sub = repo / "pkg" / "mod"
    sub.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "AGENTS.md").write_text("root rules")
    (repo / "pkg" / "CLAUDE.md").write_text("pkg rules")
    (sub / "AGENTS.md").write_text("mod rules")
    (sub / "CLAUDE.md").write_text("ignored: AGENTS.md wins in the same directory")
    files = session.project_files(sub)
    assert [f.read_text() for f in files] == ["root rules", "pkg rules", "mod rules"]
    block = session.context_block(sub)
    assert block.startswith("<context>\n<environment>\ncwd: ") and "git repository:" in block
    assert block.index("root rules") < block.index("pkg rules") < block.index("mod rules")
    assert "ignored" not in block


def test_sessions_are_listed_per_directory_most_recent_first(tmp_path):
    srv = FakeResponses([[say("one")], [say("two")]])
    try:
        session.save_setting("api_base", srv.url)
        first = session.create(tmp_path, interactive=True)
        a = runtime.Agent(first)
        a.start()
        a.submit(session.context_block(tmp_path) + "first task")
        time.sleep(0.05)
        second = session.create(tmp_path, interactive=True)
        b = runtime.Agent(second)
        b.start()
        b.submit("second task")
        session.create(tmp_path, interactive=True)             # never used: not listed
        session.create(tmp_path / "elsewhere", interactive=True)
    finally:
        srv.close()
    found = session.for_cwd(tmp_path)
    assert [s["path"] for s in found] == [second, first]
    assert found[1]["title"] == "first task"


# ---- display ------------------------------------------------------------------------------------------------------------ #
def test_renderer_shows_text_commands_output_and_context_edits():
    buf = io.StringIO()
    r = ui.Renderer(Console(file=buf, force_terminal=False, width=100, highlight=False))
    r("stream", {"event": "response.output_text.delta", "data": {"delta": "Checking "}})
    r("stream", {"event": "response.output_text.delta", "data": {"delta": "the tests."}})
    r("stream", {"event": "response.output_item.done", "data": {}})
    r("tool_start", {"name": "bash", "args": {"command": "pytest -q", "timeout_s": 600}})
    r("tool_end", {"name": "bash", "args": {}, "result": "\n".join(f"line {i}" for i in range(20)) + "\n[exit 1, 2.0s]"})
    r("transcript_edit", {"when": "mid-turn", "before": 40, "after": 12})
    out = buf.getvalue()
    assert " ├─ Checking the tests." in out and " ├─ $ pytest -q · timeout 10m 00s" in out
    assert " │    line 0" in out and "… +15 lines" in out and "line 19" in out and "exit 1 · 2.0s" in out
    assert " ◆ The model edited its own context · 40 → 12 items" in out


def test_live_commands_fold_into_one_summary_line_and_thinking_stays_out():
    """A run of shell commands folds into "Read 1 file, listed 1 directory, ran 1 shell command" once
    something else comes; reasoning summaries are not printed (only with /thinking full). A command that failed
    stays in sight under the summary, with how it ended and the end of its output."""
    buf = io.StringIO()
    r = ui.Renderer(Console(file=buf, force_terminal=False, width=100, highlight=False), live=True)
    r("stream", {"event": "response.reasoning_summary_text.delta", "data": {"delta": "**Looking around**\n\nI will list."}})
    r("stream", {"event": "response.reasoning_summary_part.done", "data": {}})
    for cmd, result in [("cd /x && ls -la", "a\n[exit 0, 0.1s]"), ("cat a.txt", "hi\n[exit 0, 0.1s]"),
                        ("pytest -q", "boom\n[exit 1, 2.0s]")]:
        r("tool_start", {"name": "bash", "args": {"command": cmd}})
        r("tool_end", {"name": "bash", "args": {"command": cmd}, "result": result})
    r("stream", {"event": "response.output_text.delta", "data": {"delta": "Done.\n"}})
    r("stream", {"event": "response.completed", "data": {}})
    out = buf.getvalue()
    assert "Looking" not in out and "cat a.txt" not in out and "ls -la" not in out
    assert " ├─ Read 1 file, listed 1 directory, ran 1 shell command · 1 failed" in out
    failed = out.split("1 failed\n")[1].splitlines()
    assert failed[0].startswith(" │    $ pytest -q") and failed[0].endswith("exit 1 · 2.0s")
    assert failed[1] == " │      boom"
    assert out.index("ran 1 shell command") < out.index("Done.")
    assert ui.command_kind("rg -n foo src") == "search" and ui.command_kind("python3 x.py") == "run"


@pytest.mark.parametrize("command, kind", [
    ("cat > calc.py << 'EOF'\ndef add(a, b):\n    return a + b\nEOF\n", "run"),   # Claude Haiku's edit, read as "Read"
    ("cat a >> b", "run"), ("echo x | tee out.txt", "run"), ("sed -i '' 's/a/b/' f.py", "run"),
    ("find . -name '*.pyc' -delete", "run"),
    ("cat a.txt 2>/dev/null", "read"), ("head -5 f > /dev/null", "read"), ("grep -n x f 2>&1", "search"),
    ("sed -n 1,5p f.py", "run"), ("ls -la", "list"),
])
def test_a_command_that_writes_a_file_is_not_summed_up_as_reading_it(command, kind):
    assert ui.command_kind(command) == kind


# ---- REPL and CLI ------------------------------------------------------------------------------------------------------- #
def test_repl_sends_a_message_with_context_runs_a_command_and_quits(tmp_path):
    srv = FakeResponses([[say("Hello from the model.")]])
    try:
        session.save_setting("api_base", srv.url)
        d = session.create(tmp_path, interactive=True)
        drv = Driver(d, tmp_path)
        drv.turn("hello there")
        drv.send("/status\r")
        wait_until(lambda: "model calls 1" in drv.out, what="/status output")
        drv.quit()
    finally:
        srv.close()
    sent = srv.requests[0]
    first = sent["input"][0]["content"][0]["text"]
    assert first.startswith("<context>\n<environment>") and first.endswith("</context>\n\nhello there")
    assert sent["instructions"].endswith(session.INTERACTIVE_NOTE + progress.PROMPT)    # progress updates: on
    assert sent["reasoning"]["summary"] == "auto"
    assert "Hello from the model." in drv.out and "Session saved" in drv.out


def test_typing_while_the_model_works_is_delivered_at_its_next_step(tmp_path):
    srv = FakeResponses([[call("bash", 1, command="sleep 1.5; echo slept")], [say("Checked both.")]])
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("check a\r")
        wait_until(lambda: drv.app.busy and srv.requests, what="the first model call")
        drv.send("also check b\r")
        wait_until(lambda: drv.app.queued == ["also check b"], what="the queued message")
        drv.wait_idle()
        drv.quit()
    finally:
        srv.close()
    assert len(srv.requests) == 2
    second = srv.requests[1]["input"]
    texts = [c.get("text", "") for i in second if i.get("role") == "user" for c in i["content"]]
    assert texts[-1] == "also check b"
    out_at = max(n for n, i in enumerate(second) if i.get("type") == "function_call_output")
    user_at = max(n for n, i in enumerate(second) if i.get("role") == "user")
    assert user_at > out_at and "Checked both." in drv.out
    assert drv.out.index("also check b") < drv.out.index("Checked both.")      # shown when the model received it


def test_esc_stops_a_running_command_and_the_session_goes_on(tmp_path):
    srv = FakeResponses([[call("bash", 1, command="echo $$ > pid; sleep 30")], [say("Stopped, as you asked.")]])
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("run the long job\r")
        wait_until(lambda: (tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip(), what="the command")
        t0 = time.time()
        drv.send("\x1b")
        drv.wait_idle()
        assert time.time() - t0 < 5
        assert "Interrupted" in drv.out
        pid = int((tmp_path / "pid").read_text())
        wait_until(lambda: subprocess.run(["ps", "-p", str(pid)], capture_output=True).returncode != 0,
                   what="the command's process to exit")
        drv.turn("ok, what happened?")
        drv.quit()
    finally:
        srv.close()
    sent = srv.requests[1]["input"]
    outputs = [i["output"] for i in sent if i.get("type") == "function_call_output"]
    assert outputs == ["[interrupted by the user before this finished]"]
    assert any("interrupted your previous turn" in t for t in developer_texts(sent))


def test_ctrl_c_cuts_a_model_response_that_is_still_streaming(tmp_path):
    from http.server import BaseHTTPRequestHandler

    from test_runtime import serve
    hold = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b'event: response.created\ndata: {"type": "response.created", "response": {}}\n\n')
            self.wfile.flush()
            hold.wait(30)                              # the model "thinks" until the test ends

    server, url = serve(Handler)
    try:
        session.save_setting("api_base", url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("think hard\r")
        wait_until(lambda: drv.app.busy and drv.app.agent._resp is not None, what="the open response")
        t0 = time.time()
        drv.send("\x03")
        drv.wait_idle()
        assert time.time() - t0 < 5 and "Interrupted" in drv.out
        drv.quit()
    finally:
        hold.set()
        server.shutdown()
        server.server_close()


def test_print_mode_writes_the_summary_to_stdout(tmp_path, monkeypatch, capsys):
    srv = FakeResponses([[call("bash", 1, command="echo hi")], [say("said hi")]])
    try:
        session.save_setting("api_base", srv.url)
        monkeypatch.chdir(tmp_path)
        assert cli.main(["-p", "say hi", "--model", "test-model"]) == 0
    finally:
        srv.close()
    captured = capsys.readouterr()
    assert captured.out == "said hi\n" and " ├─ $ echo hi" in captured.err
    assert srv.requests[0]["model"] == "test-model"
    assert srv.requests[0]["input"][0]["content"][0]["text"].endswith("</context>\n\nsay hi\n")


def test_replies_render_as_markdown_blocks():
    buf = io.StringIO()
    r = ui.Renderer(Console(file=buf, force_terminal=False, width=80, highlight=False))
    reply = ("# Plan\nSome **bold** text and `code`.\n\n- one\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n"
             "```python\nx = 1\n\ny = 2\n```\nafter")
    for piece in (reply[i:i + 7] for i in range(0, len(reply), 7)):         # arrives in arbitrary chunks
        r("stream", {"event": "response.output_text.delta", "data": {"delta": piece}})
    r("stream", {"event": "response.output_item.done", "data": {}})
    out = buf.getvalue()
    assert "**" not in out and "`code`" not in out and "Some bold text and code." in out
    assert " │  - one" in out and " │  - two" in out and "Plan" in out and "# Plan" not in out
    assert "│ a │ b │" in out and "├───┼───┤" in out                         # tables in full boxes
    assert "x = 1" in out and "y = 2" in out and "```" not in out           # the blank line stayed inside the block
    assert out.index("x = 1") < out.index("y = 2") < out.index("after")


def test_esc_esc_rewinds_the_conversation_and_the_files_to_before_a_message(tmp_path):
    """Esc Esc on an empty input lists your messages; going back before one restores the
    files and the conversation from it on, and puts the message back in the input."""
    srv = FakeResponses([[say("one")], [call("bash", 1, command="echo hi > made.txt")], [say("two")]])
    try:
        session.save_setting("api_base", srv.url)
        work = tmp_path / "work"                       # not the folder that holds the sessions
        work.mkdir()
        d = session.create(work, interactive=True)
        drv = Driver(d, work)
        drv.turn("first message")
        drv.turn("second message")
        assert (work / "made.txt").exists()
        for _ in range(2):                              # a lone Esc from a pipe waits for more input: press it
            app = drv.app.prompt.app
            app.loop.call_soon_threadsafe(lambda: (app.key_processor.feed(KeyPress(Keys.Escape)),
                                                   app.key_processor.process_keys()))
            time.sleep(0.3)
        wait_until(lambda: not drv.app.prompt.app.is_running, what="the rewind list")
        time.sleep(0.5)
        drv.send("\r")                                  # the newest message is selected
        time.sleep(0.5)
        drv.send("\r")                                  # Restore code and conversation
        wait_until(lambda: drv.app.prompt.app.is_running and drv.app.prompt.buffer.text == "second message",
                   what="the message back in the input")
        texts = [ui.user_item_text(i) for i in drv.app.agent.items]
        drv.send("\x15")                                # clear the input, then quit
        drv.quit()
    finally:
        srv.close()
    assert not (work / "made.txt").exists()
    assert any("first message" in t for t in texts) and not any("second message" in t for t in texts)
    users = [e["text"] for e in ui.export.timeline(d) if e["kind"] == "user"]
    assert users == ["first message"]
    assert "Rewound to before “second message”" in drv.out


def test_the_terminal_names_a_session_after_its_first_exchange(tmp_path, monkeypatch):
    monkeypatch.setattr(session, "auto_titles", lambda: True)
    srv = FakeResponses([[say("Hello from the model.")], [say("Greeting the model")]])
    try:
        session.save_setting("api_base", srv.url)
        d = session.create(tmp_path, interactive=True)
        drv = Driver(d, tmp_path)
        drv.turn("hello there")
        wait_until(lambda: session.info(d).get("title") == "Greeting the model", what="the name")
        drv.quit()
    finally:
        srv.close()
    assert len(srv.requests) == 2
