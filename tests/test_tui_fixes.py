"""The terminal's gaps, each closed: live command output, a picker that keeps drawing, whole placeholders, retries
that say why and how long, a resumed session that reads as it did live, and the commands and keys other coding
agents have (/fork, vim keys, search, /resume across folders, commands of your own)."""
from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from prompt_toolkit.data_structures import Size
from prompt_toolkit.document import Document
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.layout.processors import TransformationInput
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.utils import get_cwidth
from rich.console import Console
from rich.text import Text

from fakes import FakeResponses, call, say
from freehand import inputs, session, style, tui, ui
from freehand.runtime import agent as runtime
from repl_driver import Driver, wait_until

DARK = style.PALETTES["dark"]


class Sized(DummyOutput):
    def __init__(self, columns: int, rows: int = 40) -> None:
        self.columns, self.rows = columns, rows

    def get_size(self) -> Size:
        return Size(rows=self.rows, columns=self.columns)


def host(**more):
    return SimpleNamespace(busy=False, palette=DARK, activity=lambda: [], **more)


def plain(frags):
    return "".join(t for _, t in frags)


def screen(width=100, height=40):
    log = tui.ScreenLog()
    console = Console(file=log, force_terminal=True, width=width, height=height, highlight=False, color_system=None)
    logc = tui.LogConsole(console, log)
    r = ui.Renderer(console, live=True, draw_spinner=False)
    r.logc, r.live_blocks = logc, True
    return r, log, logc


def said(drv, text):
    wait_until(lambda: text in drv.out, what=f"{text!r} on screen")


def asked(drv, title):
    wait_until(lambda: drv.app.asking == title, what=f"the question {title!r}")


def back(drv):
    wait_until(lambda: drv.app.asking is None and drv.app.prompt.app.is_running, what="the input")


def started(tmp_path, script, **settings):
    srv = FakeResponses(script)
    session.save_setting("api_base", srv.url)
    for k, v in settings.items():
        session.save_setting(k, v)
    return srv, Driver(session.create(tmp_path, interactive=True), tmp_path)


# ---- 1. what a running command writes, as it comes ------------------------------------------------------------------
def test_the_models_command_shows_the_end_of_its_output_while_it_runs_and_ctrl_o_all_of_it(tmp_path):
    srv, drv = started(tmp_path, [[call("bash", 1, command="for i in 1 2 3 4 5 6; do echo line$i; done; "
                                                         "echo $$ > pid; sleep 30")]])
    try:
        drv.send("run it\r")
        wait_until(lambda: (tmp_path / "pid").exists(), what="the command")
        wait_until(lambda: "line6" in plain(drv.app.activity()), what="the live tail")
        shown = plain(drv.app.activity())
        assert "line3" in shown and "line2" not in shown                 # its last lines: four of them
        assert drv.app.renderer.output_so_far().splitlines()[:2] == ["line1", "line2"]
        drv.send("\x1b")
        drv.wait_idle()
        drv.quit()
    finally:
        srv.close()


def test_ctrl_o_shows_a_running_command_whole_with_every_line_of_a_heredoc():
    r, log, _ = screen()
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"fh-tail-{os.getpid()}.txt"
    command = "cat > notes.md << 'EOF'\nfirst line\nsecond line\nEOF\nwc -l notes.md"
    out.write_text(f"$ {command}\n3 notes.md\n")
    try:
        r.expanded = True
        r("model_call", {"turn": 1})
        r("tool_start", {"name": "bash", "args": {"command": command}, "output": str(out)})
        r.group.block.changed()
        text = "\n".join(log.lines)
        assert "running" in text and "3 notes.md" in text                   # what it wrote so far
        assert "first line" in text and "second line" in text and "EOF" in text   # the heredoc whole
    finally:
        out.unlink()


def test_your_own_command_streams_its_output_to_the_screen(tmp_path):
    chunks: list[bytes] = []
    box = []
    t = threading.Thread(target=lambda: box.append(inputs.run_shell(
        "echo first; sleep 1; echo second", tmp_path, output=chunks)), daemon=True)
    t.start()
    wait_until(lambda: "first" in inputs.shown_so_far(chunks), what="the first line, before the end")
    assert box == []
    t.join(10)
    assert box[0][0] == 0 and inputs.shown_so_far(chunks).split() == ["first", "second"]
    assert inputs.shown_so_far([b"50%\r75%\r100%\ndone\n"]) == "100%\ndone\n"   # a progress bar as it stands

    tail = ["one", "two"]
    with create_pipe_input() as inp:
        release = threading.Event()
        got = []
        th = threading.Thread(target=lambda: got.append(tui.wait(
            "Running x", lambda: release.wait(10), style=style.pt_style(DARK), input=inp, output=Sized(80),
            tail=lambda: "\n".join(tail))), daemon=True)
        th.start()
        wait_until(lambda: tui._questions, what="the wait")
        body = tui._questions[-1].layout.container.children[0].content.text()
        assert "one" in plain(body) and "ctrl+o all of it" in plain(body)
        release.set()
        th.join(10)
    assert got and got[0][0] is True


# ---- 2. a question open while the model works ---------------------------------------------------------------------- #
def test_a_picker_open_during_a_turn_is_drawn_again_as_the_log_grows(tmp_path, monkeypatch):
    srv, drv = started(tmp_path, [[call("bash", 1, command="echo $$ > pid; sleep 3")], [say("done")]])
    try:
        drv.send("work\r")
        wait_until(lambda: (tmp_path / "pid").exists(), what="the command")
        drv.send("/theme\r")
        asked(drv, "Theme")
        question = tui._questions[-1]
        seen = []
        monkeypatch.setattr(question, "invalidate", lambda: seen.append(1))
        drv.app.refresh()                                               # what a print into the log calls
        assert seen
        drv.send("\x1b")
        back(drv)
        drv.wait_idle()
        drv.quit()
    finally:
        srv.close()


# ---- 3. placeholders -------------------------------------------------------------------------------------------------
def test_backspace_takes_a_paste_placeholder_out_whole_and_the_history_keeps_the_text(tmp_path):
    srv, drv = started(tmp_path, [[say("30")]])
    try:
        buffer = drv.app.prompt.buffer
        pasted = "\n".join(str(i) for i in range(1, 31)) + "\n"
        drv.send("\x1b[200~" + pasted + "\x1b[201~")
        wait_until(lambda: buffer.text == "[Pasted text #1 +30 lines] ", what="the placeholder")
        drv.send("\x7f")                                                  # the space
        drv.send("\x7f")                                                  # the placeholder, whole
        wait_until(lambda: buffer.text == "", what="the placeholder gone whole")
        drv.send("\x1b[200~" + pasted + "\x1b[201~")
        wait_until(lambda: buffer.text.startswith("[Pasted text #2"), what="the second paste")
        buffer.cursor_position = 10                                       # inside it: Delete takes all of it
        drv.send("\x1b[3~")
        wait_until(lambda: buffer.text == " ", what="deleted forward whole")
        drv.send("\x7f\x1b[200~" + pasted + "\x1b[201~count")
        drv.turn("")
        strings = buffer.history.get_strings()
        assert strings[-1].startswith("1\n2\n3") and "30\n count" in strings[-1]
        assert "[Pasted text" not in strings[-1]
        drv.quit()
    finally:
        srv.close()


# ---- 4. failures and retries ----------------------------------------------------------------------------------------
def test_a_retry_counts_down_and_says_what_the_service_said():
    r = ui.Renderer(Console(file=io.StringIO()), live=True, draw_spinner=False)
    r("model_call", {"turn": 1})
    r("retry", {"reason": "HTTP 429", "status": 429, "wait_s": 8, "attempt": 1,
                "detail": "Rate limit reached for requests"})
    doing = r.doing()
    assert doing.startswith("Retrying in 8s · HTTP 429: Rate limit reached") or doing.startswith("Retrying in 7s")
    r.retry_until = time.time() - 1
    assert r.doing().startswith("Retrying now")
    r("model_call", {"turn": 1})
    assert r.doing() == "Thinking"
    r.phase_t0 = time.time() - 30                                         # half a minute and not a byte back
    r.server = "127.0.0.1:4000"
    assert r.doing() == "Waiting for 127.0.0.1:4000 to answer"
    r("stream", {"event": "response.created", "data": {}})
    assert r.doing() == "Thinking"                                        # it answered: the model thinks


def test_transport_fallback_is_shown_once_without_a_retry_count():
    output = io.StringIO()
    r = ui.Renderer(Console(file=output, width=160), live=False, draw_spinner=False)
    r("model_call", {"turn": 1})
    r("stream", {"event": "response.output_text.delta", "data": {"delta": "unfinished output"}})
    r("transport_fallback", {"message": "Falling back from WebSockets to HTTPS transport.",
                             "detail": "The connection closed."})
    shown = output.getvalue()
    assert shown.count("Falling back") == 1 and "The connection closed." in shown
    assert "attempt" not in shown and "retrying in" not in shown
    assert not r.partial and "attempt" not in r.retrying


def test_a_refused_connection_to_this_machine_is_said_soon_with_what_to_start(tmp_path, monkeypatch):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                                             # nothing listens there now
    d = session.create(tmp_path, interactive=True, overrides={
        "provider": "openai-chat", "api_base": f"http://127.0.0.1:{port}/v1", "model": "m", "api_key_env": None})
    a = runtime.Agent(d)
    a.log_to_stderr = False
    a.start()
    waits = []
    a._sleep = lambda s: waits.append(s)
    with pytest.raises(runtime.ModelError) as got:
        a.call_model()
    assert len(waits) == runtime.LOCAL_REFUSED_TRIES - 1                  # a couple of tries, not five minutes
    text = a.failure_text(got.value)
    assert f"nothing is listening at 127.0.0.1:{port}" in text and "start the server" in text
    assert runtime.refused_here(ConnectionRefusedError(), "http://localhost:1")
    assert not runtime.refused_here(ConnectionRefusedError(), "https://api.openai.com/v1")


def test_a_refused_key_is_fixed_with_login_in_the_terminal(tmp_path):
    a = runtime.Agent(session.create(tmp_path, interactive=True))
    a.start()
    err = runtime.ModelError(401, json.dumps({"error": {"message": "bad key"}}))
    assert "`freehand login`" in a.failure_text(err)
    a.login_hint = "/login"
    assert "/login" in a.failure_text(err) and "freehand login" not in a.failure_text(err)


# ---- 5. a resumed session -------------------------------------------------------------------------------------------
def test_a_resumed_session_reads_as_it_did_live(tmp_path):
    srv, drv = started(tmp_path, [[say("one")], [call("bash", 1, command="echo $$ > pid; sleep 30")],
                                  [say("three")]])
    try:
        drv.turn("first")
        drv.send("second\r")
        wait_until(lambda: (tmp_path / "pid").exists(), what="the command")
        drv.send("\x1b")
        drv.wait_idle()
        drv.turn("third")
        d = drv.app.dir
        drv.quit()
    finally:
        srv.close()
    buf = io.StringIO()
    app = ui.Interactive(d, tmp_path, console=Console(file=buf, force_terminal=False, width=100),
                         pt_output=DummyOutput())
    app.banner()
    text = buf.getvalue()
    assert text.count("╰─ ✓ Worked for") == 2 and "╰─ Interrupted" in text     # every turn closed, as live
    assert "Ran 1 shell command · stopped" in text
    resumed = [line for line in text.splitlines() if "Resumed ·" in line]
    assert resumed and resumed[0].startswith("  Resumed")                     # not on the last turn's thread
    assert text.index("╰─ ✓ Worked") < text.index("› second") < text.index("› third")


def long_session(tmp_path, turns):
    """A session of *turns* exchanges, written as the runtime journals them (quicker than running them)."""
    d = session.create(tmp_path, interactive=True)
    t = time.time() - 1000
    (d / "log").mkdir(exist_ok=True)
    with open(d / "log" / "journal.jsonl", "w") as f:
        for i in range(turns):
            f.write(json.dumps({"ts": t + 10 * i, "kind": "user", "text": f"message {i}"}) + "\n")
            f.write(json.dumps({"ts": t + 10 * i + 3, "kind": "assistant", "text": f"reply {i}"}) + "\n")
    (d / "transcript.json").write_text(json.dumps({"items": [{"role": "user", "content": "message 0"}]}))
    (d / ".state").mkdir(exist_ok=True)
    (d / ".state" / "meta.json").write_text(json.dumps({"turn": turns, "status": "idle"}))
    return d


def test_a_long_session_shows_its_last_steps_and_ctrl_o_draws_the_rest(tmp_path):
    d = long_session(tmp_path, 24)
    buf = io.StringIO()
    app = ui.Interactive(d, tmp_path, console=Console(file=buf, force_terminal=False, width=100),
                         pt_output=DummyOutput())
    app.banner()
    assert app.hidden_steps == 8 and "… 8 earlier steps · ctrl+o shows them" in buf.getvalue()
    assert "message 3" not in buf.getvalue() and "message 4" in buf.getvalue()
    buf.truncate(0)
    app.replay(resumed=False, every=True)
    assert "message 0" in buf.getvalue() and app.hidden_steps == 0

    log = tui.ScreenLog()                                                  # on the full screen, ctrl+o draws them
    full = ui.Interactive(d, tmp_path, console=Console(file=log, force_terminal=True, width=100, color_system=None),
                          pt_output=DummyOutput())
    full.log, full.logc = log, tui.LogConsole(full.c, log)
    full.renderer.logc, full.renderer.live_blocks = full.logc, True
    full.banner()
    assert "message 3" not in "\n".join(log.lines) and full.hidden_steps == 8
    full.expand_last()
    assert "message 0" in "\n".join(log.lines) and full.hidden_steps == 0


def test_images_are_counted_in_words():
    r = ui.Renderer(Console(file=io.StringIO(), width=80), live=True, draw_spinner=False)
    r.replay({"kind": "user", "text": "look", "images": 1})
    r.replay({"kind": "user", "text": "look", "images": 2})
    text = r.c.file.getvalue()
    assert "1 image" in text and "2 images" in text and "image(s)" not in text
    assert ui.size_text(512) == "512 bytes" and ui.size_text(2048) == "2 KB" and ui.size_text(3 << 20) == "3.0 MB"


# ---- 6. /new and /resume --------------------------------------------------------------------------------------------
def test_new_starts_on_a_clean_page_and_keeps_this_processes_model_and_effort(tmp_path):
    srv, drv = started(tmp_path, [[say("hi")]])
    try:
        drv.app.overrides = {"reasoning_effort": "low", "model": "fake-small"}    # as --effort low --model gave
        drv.turn("hello")
        drv.send("/new\r")
        said(drv, "New session")
        cfg = drv.app.agent.cfg
        assert cfg["reasoning_effort"] == "low" and cfg["model"] == "fake-small"
        after = drv.out.split("› /new", 1)[1]
        assert "─" * 50 in after and "Freehand" in after                         # a rule, then the welcome
        drv.quit()
    finally:
        srv.close()


# ---- 7. widths in cells ----------------------------------------------------------------------------------------------
def test_rows_with_wide_characters_line_up_in_pickers_and_the_menu():
    rows = [("中文名字的会话", "5m ago"), ("plain title", "1h ago"), ("emoji 🎉 party", "2d ago"),
            ("x", "a"), ("y", "b"), ("z", "c"), ("w", "d")]
    text = plain(tui.picker_body("Resume", rows, list(range(len(rows))), 1, 80))
    cols = {get_cwidth(line.split("  ago")[0][:line.index(" ago")]) for line in text.splitlines() if " ago" in line}
    assert len(cols) == 1                                                  # every detail starts in one column
    area = tui.InputArea(host(footer_parts=lambda: ("m", None, "")),
                         commands={"/中文": "wide", "/ab": "narrow"}, files=None, history=InMemoryHistory(),
                         style=style.pt_style(DARK), input=create_pipe_input().__enter__(), output=Sized(60))
    area.buffer.set_document(Document("/", 1))
    lines = plain(area._menu()).split("\n")
    assert len({get_cwidth(line.split("wide")[0].split("narrow")[0]) for line in lines}) == 1


# ---- 8. the editor --------------------------------------------------------------------------------------------------
def test_the_editor_opens_at_the_end_of_what_is_typed(tmp_path, monkeypatch):
    for name, arg in (("nano", "+2,6"), ("vim", "+normal! G$"), ("emacs", "+2:6"), ("vi", "+2")):
        exe = tmp_path / name
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        monkeypatch.setenv("VISUAL", str(exe))
        assert tui.editor_command("/tmp/x.md", "first\nabcde") == [str(exe), arg, "/tmp/x.md"]
    monkeypatch.setenv("VISUAL", "code --wait")
    assert tui.editor_command("/tmp/x.md", "a") == ["code", "--wait", "/tmp/x.md"]


# ---- 9. the footer and shell mode ------------------------------------------------------------------------------------
def footer(columns):
    area = tui.InputArea(host(footer_parts=lambda: ("gpt-6.1-sol · high", 0.42, "≈$1.23")), commands={}, files=None,
                         history=InMemoryHistory(), style=style.pt_style(DARK),
                         input=create_pipe_input().__enter__(), output=Sized(columns))
    return area, plain(area._footer())


def test_the_footer_keeps_the_cost_and_the_hint_before_the_bar_and_shell_mode_has_one_mark():
    _, at_70 = footer(70)
    assert "? for shortcuts" in at_70 and "≈$1.23" in at_70 and "42% context" in at_70 and "━" not in at_70
    area, _ = footer(80)
    area.buffer.set_document(Document("!ls", 3))
    frags = [("", c) for c in "!ls"]
    shown = tui.ShellMark().apply_transformation(TransformationInput(
        area.input_window.content, area.buffer.document, 0, lambda i: i, frags, 80, 1))
    assert plain(shown.fragments) == "! ls" and shown.source_to_display(3) == 4
    assert area.input_window.get_line_prefix(0, 0) == []                  # the ! is the mark: no "! " before it


# ---- 10. Esc at once in a question ----------------------------------------------------------------------------------
def test_esc_leaves_the_key_question_at_once():
    with create_pipe_input() as inp:
        box = []
        t = threading.Thread(target=lambda: box.append(tui.secret("Key", style=style.pt_style(DARK), input=inp,
                                                                  output=DummyOutput())), daemon=True)
        t.start()
        wait_until(lambda: tui._questions, what="the question")
        time.sleep(0.2)
        t0 = time.time()
        inp.send_text("\x1b")
        t.join(5)
    assert box == [None] and time.time() - t0 < 0.6                        # not the second Alt-keys waited for


# ---- 11. /status -------------------------------------------------------------------------------------------------- #
def test_status_names_the_key_in_use_the_way_the_credentials_list_does(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GATEWAY_KEY", raising=False)
    from freehand.runtime import auth
    auth.Store().set_api_key("GATEWAY_KEY", "sk-gw-test")
    auth.Store().set_api_key("ANTHROPIC_API_KEY", "sk-ant-test")
    d = session.create(tmp_path, interactive=True, overrides={
        "provider": "anthropic", "api_base": "http://127.0.0.1:4000", "api_key_env": "GATEWAY_KEY",
        "model": "claude-haiku-4-5"})
    app = ui.Interactive(d, tmp_path, console=Console(file=io.StringIO(), width=120), pt_output=DummyOutput())
    assert ui.plan_text(app.agent) == "Anthropic API via 127.0.0.1:4000 · GATEWAY_KEY saved"
    creds = app.credentials()
    assert "GATEWAY_KEY saved (in use)" in creds and "ANTHROPIC_API_KEY saved" in creds


# ---- 12. /diff all ------------------------------------------------------------------------------------------------- #
def test_diff_all_covers_the_whole_session_and_says_which_range(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    srv, drv = started(work, [[call("bash", 1, command="echo one > a.txt")], [say("ok")],
                              [call("bash", 2, command="echo two > b.txt")], [say("ok")]])
    try:
        drv.turn("make a")
        drv.turn("make b")
        drv.send("/diff\r")
        said(drv, "1 file changed since your last message, “make b” (/diff all: the whole session)")
        drv.send("/diff all\r")
        said(drv, "2 files changed since your first message, “make a”")
        drv.quit()
    finally:
        srv.close()


# ---- 13. the mouse ------------------------------------------------------------------------------------------------- #
def test_a_drag_copies_the_text_not_the_thread_and_a_double_click_takes_a_word(tmp_path, monkeypatch):
    r, log, _ = screen()
    r.user("question")
    r.c.print(r.threaded(Text("Some reply text\nover two lines")))
    log.view(40)
    rows = log.lines
    start = next(i for i, line in enumerate(rows) if "Some reply" in line)
    log.press(start, 0)
    log.drag(start + 1, 40)
    assert log.selected() == "Some reply text\nover two lines"
    log.release()
    log.press(start, 9)
    log.press(start, 9)                                                    # twice, quickly
    assert log.selected() == "reply"
    srv, drv = started(tmp_path, [])
    try:
        drv.send("/mouse\r")
        said(drv, "Mouse off")
        assert tui.mouse_capture[0] is False and session.load_settings()["mouse"] is False
        drv.send("/mouse\r")
        said(drv, "Mouse on")
        assert tui.mouse_capture[0] is True
        drv.quit()
    finally:
        srv.close()


# ---- 14. /theme auto ----------------------------------------------------------------------------------------------- #
def test_theme_auto_asks_the_terminal_at_every_start(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["light"])                       # what OSC 11 answered at this start
    srv, drv = started(tmp_path, [])
    try:
        drv.send("/theme auto\r")
        said(drv, "Theme: auto")
        assert session.load_settings()["theme"] == "auto" and drv.app.renderer.theme == "light"
        drv.quit()
    finally:
        srv.close()


# ---- 15. small things ------------------------------------------------------------------------------------------------
def test_undo_asks_with_keeping_the_files_first(tmp_path):
    srv, drv = started(tmp_path, [[call("bash", 1, command="echo x > made.txt")], [say("made")]])
    try:
        drv.turn("make a file " + "with a long description " * 5)
        drv.send("/undo\r")
        asked(drv, "Undo these changes?")
        drv.send("\r")                                                     # Enter by habit keeps them
        said(drv, "Kept.")
        assert (tmp_path / "made.txt").exists()
        assert "…”" in drv.out                                            # the label says it was cut
        drv.quit()
    finally:
        srv.close()


def test_ctrl_d_while_the_model_works_asks_in_a_flash_not_in_the_conversation(tmp_path):
    srv, drv = started(tmp_path, [[call("bash", 1, command="echo $$ > pid; sleep 30")]])
    try:
        drv.send("work\r")
        wait_until(lambda: (tmp_path / "pid").exists(), what="the command")
        drv.send("\x04")
        wait_until(lambda: "Ctrl-D again" in drv.app.prompt.flash_text, what="the flash")
        assert "The model is working" not in drv.out and drv.app.busy
        drv.send("\x04")                                                   # again: it stops and quits
        drv.thread.join(30)
        assert drv.rc == 0
    finally:
        srv.close()


def test_resizing_while_scrolled_back_keeps_the_place():
    r, log, logc = screen(width=80, height=20)
    for i in range(60):
        r.c.print(f"line {i} " + "word " * 12)
    log.view(20)
    log.scroll(40)
    log.view(20)
    top = log.plain(log.top)
    logc.reflow(60)
    log.view(20)
    assert log.offset > 0 and top.split()[1] in log.plain(log.top)


def test_folders_are_offered_after_an_at_sign(tmp_path):
    (tmp_path / "src" / "deep").mkdir(parents=True)
    (tmp_path / "src" / "deep" / "app.py").write_text("x")
    (tmp_path / "readme.md").write_text("x")
    found = inputs.FileIndex(tmp_path).matches("src")
    assert "src/" in found and "src/deep/" in found and "src/deep/app.py" in found


def test_the_history_puts_this_folders_messages_first(tmp_path):
    path = tmp_path / "history"
    inputs.ProjectHistory(str(path), tmp_path / "a").store_string("from a")
    inputs.ProjectHistory(str(path), tmp_path / "b").store_string("from b")
    with open(path, "a") as f:
        f.write("\n# 2025-01-01 00:00:00\n+old entry\n")                    # written before folders were kept
    assert list(inputs.ProjectHistory(str(path), tmp_path / "a").load_history_strings()) == [
        "from a", "old entry", "from b"]


def test_the_headless_summary_is_one_line_the_terminal_wraps(tmp_path):
    srv = FakeResponses([[say("done")]])
    try:
        session.save_setting("api_base", srv.url)
        d = session.create(tmp_path, interactive=False)
        buf = io.StringIO()
        ui.run_headless(d, console=Console(file=buf, width=60, force_terminal=False), message="go")
    finally:
        srv.close()
    last = [line for line in buf.getvalue().splitlines() if "session " in line]
    assert last and last[-1].endswith(str(d)) and not last[-1].rstrip().endswith("·")


def test_a_backslash_before_the_cursor_starts_a_new_line(tmp_path):
    srv, drv = started(tmp_path, [])
    try:
        buffer = drv.app.prompt.buffer
        drv.send("ab\\cd")
        wait_until(lambda: buffer.text == "ab\\cd", what="the typing")
        drv.send("\x1b[D\x1b[D\r")                                         # ← ← Enter
        wait_until(lambda: buffer.text == "ab\ncd", what="the new line")
        assert drv.app.turns_started == 0
        drv.send("\x1b\x1b")
        drv.quit()
    finally:
        srv.close()


def test_the_model_picker_takes_a_name_it_does_not_list(tmp_path):
    srv, drv = started(tmp_path, [])
    try:
        drv.app.models = lambda: ["gpt-5", "gpt-5-mini"]
        drv.send("/model\r")
        asked(drv, "Model")
        time.sleep(0.2)
        drv.send("my-own-model\r")
        wait_until(lambda: drv.app.agent.cfg["model"] == "my-own-model", what="the typed name")
        back(drv)
        drv.send("\x1bp")                                                  # Alt-P opens the picker too
        asked(drv, "Model")
        drv.send("\x1b")
        back(drv)
        drv.quit()
    finally:
        srv.close()


# ---- 16. parity -------------------------------------------------------------------------------------------------- #
def test_fork_goes_on_in_a_copy_and_leaves_the_session_as_it_was(tmp_path):
    srv, drv = started(tmp_path, [[say("first reply")], [say("second reply")]])
    try:
        drv.turn("remember 42")
        before = drv.app.dir
        items = len(drv.app.agent.items)
        drv.send("/branch\r")
        said(drv, "Forked into")
        assert drv.app.dir != before and len(drv.app.agent.items) == items
        drv.turn("what was it?")
        drv.quit()
    finally:
        srv.close()
    assert "remember 42" in json.dumps(srv.requests[1]["input"])            # the copy has the conversation
    assert len(json.loads((before / "transcript.json").read_text())["items"]) == items   # the source is as it was
    assert session.info(drv.app.dir)["title"].endswith("(branch)")
    copy = session.fork(before)                                             # what --resume ID --fork does
    assert copy != before and len(json.loads((copy / "transcript.json").read_text())["items"]) == items


def test_vim_keys_in_the_input(tmp_path):
    srv, drv = started(tmp_path, [])
    try:
        buffer = drv.app.prompt.buffer
        drv.send("/vim\r")
        said(drv, "Vim keys in the input")
        assert drv.app.prompt.vim and session.load_settings()["editor_mode"] == "vim"
        drv.send("hello world")
        wait_until(lambda: buffer.text == "hello world", what="the typing")
        drv.send("\x1b")
        time.sleep(0.3)
        drv.send("0xx")
        wait_until(lambda: buffer.text == "llo world", what="normal-mode edits")
        drv.send("A!")
        wait_until(lambda: buffer.text == "llo world!", what="typing again")
        drv.send("\x1b")
        time.sleep(0.3)
        drv.send("\x1b")
        time.sleep(0.3)
        drv.send("\x1b")
        wait_until(lambda: buffer.text == "", what="Esc Esc clears, from normal mode")
        drv.send("i/vim\r")
        said(drv, "The usual keys")
        assert not drv.app.prompt.vim
        drv.quit()
    finally:
        srv.close()


def test_search_marks_the_matches_and_moves_between_them():
    r, log, _ = screen(height=10)
    for i in range(30):
        r.c.print(f"row {i}" + (" needle" if i in (3, 12, 25) else ""))
    log.view(10)
    assert log.search("needle") == (3, 3)                                  # the newest first, as `less` from the end
    assert log.found[0] == log.lines.index("row 25 needle")
    assert log.search("needle", -1) == (2, 3) and log.search("needle", -1) == (1, 3)
    assert log.search("needle", -1) == (3, 3)                              # round again
    assert log.search("needle", 1) == (1, 3)
    shown = log.view(10)
    assert any("class:search" in st for line in shown for st, _ in line)
    log.end_search()
    assert log.query == "" and log.search("nothing here") == (0, 0)
    area = tui.InputArea(host(footer_parts=lambda: ("m", None, "")), commands={}, files=None,
                         history=InMemoryHistory(), style=style.pt_style(DARK),
                         input=create_pipe_input().__enter__(), output=Sized(80), log=log)
    area.start_find()
    area.find.text = "needle"
    assert area.found == (3, 3) and "3 of 3" in plain(area._footer())
    area.step_find(-1)
    assert area.found == (2, 3)
    area.end_find()
    assert area.finding is None and log.query == ""


def test_alt_up_and_down_move_between_your_messages_and_end_goes_to_the_newest():
    r, log, _ = screen(height=10)
    for i in range(4):
        r.user(f"question {i}")
        for j in range(12):
            r.c.print(f"answer {i}.{j}")
        r.close_turn(Text("done"))
    log.view(10)
    assert log.to_mark(-1) and log.plain(log.offset and log._count() - log.offset - 10).strip() == "› question 3"
    log.view(10)
    assert log.to_mark(-1)
    log.view(10)
    assert log.plain(log.top).strip() == "› question 2"
    assert log.to_mark(1)
    log.view(10)
    assert log.plain(log.top).strip() == "› question 3"
    log.bottom()
    assert log.offset == 0


def test_resume_lists_this_folder_then_every_folder_and_renames_and_deletes(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    srv = FakeResponses([[say("there")], [say("here")]])
    try:
        session.save_setting("api_base", srv.url)
        elsewhere = Driver(session.create(other, interactive=True), other)
        elsewhere.turn("in the other folder")
        theirs = elsewhere.app.dir
        elsewhere.quit()
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("/resume\r")
        asked(drv, "Resume a session")
        drv.send("\x01")                                                   # Ctrl-A: every folder's
        asked(drv, "Resume a session · every folder")
        drv.send("\x12")                                                   # Ctrl-R: rename it
        asked(drv, "Rename the session")
        drv.send("\x15renamed here\r")
        asked(drv, "Resume a session · every folder")
        assert session.info(theirs)["title"] == "renamed here"
        drv.send("\r")                                                     # resume it
        back(drv)
        assert drv.app.dir == theirs and drv.app.cwd == other
        said(drv, "This session works in")
        drv.send("/new\r")
        said(drv, "New session")
        back(drv)
        drv.send("/resume\r")
        asked(drv, "Resume a session")
        drv.send("\x04")                                                   # Ctrl-D: delete, asked first
        asked(drv, "Delete “renamed here”?")
        drv.send("\x1b[B\r")
        said(drv, "No earlier sessions.")                                    # that was the only one
        back(drv)
        drv.quit()
    finally:
        srv.close()
    assert not theirs.exists() and (session.auth.home() / "trash" / theirs.name).is_dir()


def test_commands_of_your_own_are_in_the_menu_and_send_their_text(tmp_path):
    from freehand.runtime import auth
    (auth.home() / "commands").mkdir(parents=True)
    (auth.home() / "commands" / "explain.md").write_text("---\ndescription: explain a file\n---\n"
                                                         "Explain $ARGUMENTS to me simply.\n")
    srv, drv = started(tmp_path, [[say("ok")], [say("reviewed")]])
    try:
        menu = drv.app.menu_commands()
        assert list(menu)[:len(ui.COMMANDS)] == list(ui.COMMANDS)           # Freehand's own first
        assert menu["/explain"] == "explain a file" and "/review" in menu and "/init" in menu
        drv.turn("/explain main.py")
        assert "Explain main.py to me simply." in json.dumps(srv.requests[0]["input"])
        assert "› /explain main.py" in drv.out
        drv.turn("/review")
        assert "Review my uncommitted changes" in json.dumps(srv.requests[1]["input"])
        drv.send("/nosuchthing\r")
        said(drv, "No command /nosuchthing")
        drv.send("\x1b\x1b")
        drv.quit()
    finally:
        srv.close()
    assert len(srv.requests) == 2


def test_copy_takes_an_earlier_reply_or_a_code_block(tmp_path, monkeypatch):
    copied = []
    monkeypatch.setattr(tui, "copy_to_clipboard", lambda text, output: copied.append(text))
    srv, drv = started(tmp_path, [[say("first answer")],
                                  [say("Two ways:\n\n```python\nprint(1)\n```\n\nor\n\n```sh\necho 2\n```")]])
    try:
        drv.turn("one")
        drv.turn("two")
        drv.send("/copy 2\r")
        said(drv, "Copied the model's reply 2 from the end")
        drv.send("/copy code\r")
        asked(drv, "Copy which code block?")
        drv.send("\x1b[B\r")
        said(drv, "Copied the model's code block from the last reply")
        drv.send("/copy 9\r")
        said(drv, "There are 2 replies to copy from.")
        drv.quit()
    finally:
        srv.close()
    assert copied == ["first answer", "echo 2"]


def test_ctrl_r_searches_what_was_sent_while_the_model_works_and_ctrl_l_redraws(tmp_path):
    srv, drv = started(tmp_path, [[say("one")], [call("bash", 1, command="echo $$ > pid; sleep 30")]])
    try:
        drv.turn("an earlier message")
        drv.send("work\r")
        wait_until(lambda: (tmp_path / "pid").exists(), what="the command")
        drv.send("\x0c")                                                   # Ctrl-L: drawn again, nothing typed
        assert drv.app.prompt.buffer.text == ""
        drv.send("\x12")
        asked(drv, "Search what you sent")
        drv.send("earlier\r")
        back(drv)
        wait_until(lambda: drv.app.prompt.buffer.text == "an earlier message", what="the pick")
        assert drv.app.busy
        drv.send("\x1b")
        drv.wait_idle()
        drv.send("\x1b\x1b")
        drv.quit()
    finally:
        srv.close()


def test_leaving_says_the_tokens_and_the_cost(tmp_path):
    srv, drv = started(tmp_path, [[say("hi")]])
    try:
        drv.turn("hello")
        bye = drv.app.goodbye()
        drv.quit()
    finally:
        srv.close()
    assert bye.startswith("Session saved · 1.0K in · 50 out") and "--resume" in bye


def test_a_reply_stopped_midway_is_kept_for_the_model_as_in_the_browser(tmp_path):
    from test_web_server_extras import Stalls
    srv = Stalls()
    try:
        session.save_setting("api_base", srv.url)
        drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
        drv.send("tell me\r")
        wait_until(lambda: drv.app._said == "Half of a reply", what="the start of the reply")
        drv.send("\x1b")
        drv.wait_idle()
        drv.turn("go on")
        drv.quit()
    finally:
        srv.close()
    again = srv.requests[1]["input"]
    said = [i for i in again if i.get("role") == "assistant"]
    assert said and said[-1]["content"] == [{"type": "output_text", "text": "Half of a reply"}]
    assert again.index(said[-1]) < len(again) - 1


def test_the_model_list_is_kept_and_fetched_again_behind_it_when_old(monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "_fetch_models", lambda cfg: calls.append(1) or [f"m{len(calls)}"])
    cfg = {"provider": "openai-responses", "api_base": "https://example.test/v1", "api_key_env": "K"}
    assert ui.models_now(cfg) == ["m1"] and ui.models_now(cfg) == ["m1"] and len(calls) == 1
    ui.warm_models(cfg)                                    # off in tests unless asked for
    monkeypatch.setattr(ui, "WARM", True)
    ui._models_seen[ui.models_key(cfg)] = (time.time() - ui.MODELS_FRESH_S - 1, ["m1"])
    assert ui.models_now(cfg) == ["m1"]                    # the old list at once ...
    wait_until(lambda: ui._models_seen[ui.models_key(cfg)][1] == ["m2"], what="the list fetched again")
    other = {**cfg, "api_base": "https://other.test/v1"}   # ... and another service has a list of its own
    ui.warm_models(other)
    wait_until(lambda: ui.models_key(other) in ui._models_seen, what="the warm fetch")
    assert len(calls) == 3
