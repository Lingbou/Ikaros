"""Appearance changes are terminal input, not keystrokes or messages to the model."""
from __future__ import annotations

import io
import os
import re
import termios
import threading
from types import SimpleNamespace

import pytest
from prompt_toolkit.document import Document
from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.input.vt100_parser import Vt100Parser
from prompt_toolkit.keys import Keys
from prompt_toolkit.output import DummyOutput
from prompt_toolkit.output.plain_text import PlainTextOutput
from prompt_toolkit.selection import SelectionState
from rich.console import Console
from rich.text import Text

from fakes import FakeResponses, say
from freehand import session, style, tui, ui
from freehand.terminal_theme import ColorParser, TerminalTheme
from pty_driver import Pty, environment
from repl_driver import Driver, wait_until


@pytest.mark.parametrize("reply,expected", [
    ("rgb:0/0/0", "dark"), ("rgb:f/f/f", "light"),
    ("rgb:00/00/00", "dark"), ("rgb:ff/ff/ff", "light"),
    ("rgb:0000/0000/0000", "dark"), ("rgb:FFFF/FFFF/FFFF", "light"),
    ("\x1b]11;rgb:ffff/ffff/ffff\x07", "light"),
    ("\x1b]11;rgb:0000/0000/0000\x1b\\", "dark"),
    ("rgb:/0/0", None), ("rgb:gg/ff/ff", None), ("rgb:fffff/0/0", None), ("not a color", None),
])
def test_background_replies(reply, expected):
    assert style.background_theme(reply) == expected


@pytest.mark.parametrize("report", ["\x1b[?997;2n", "\x1b[?2031;2$y", "\x1b]11;rgb:ffff/ffff/ffff\x1b\\",
                                    "\x1b]11;rgb:0/0/0\x07"])
def test_reports_can_split_at_every_byte_without_becoming_keys(report):
    for split in range(len(report) + 1):
        keys, reports = [], []
        parser = ColorParser(keys.append, lambda m: reports.append(m.group()))
        parser.feed("before" + report[:split])
        if split >= 3:
            parser.flush()
        parser.feed(report[split:] + "after\x1b[D")
        parser.flush()
        assert reports == [report]
        assert "".join(k.data for k in keys[:-1]) == "beforeafter"
        assert keys[-1].key == Keys.Left


def test_slow_reports_survive_escape_timeout_but_escape_and_alt_keys_still_work():
    keys, reports = [], []
    parser = ColorParser(keys.append, lambda m: reports.append(m.group()))
    parser.feed("\x1b[?997;")
    parser.flush()
    assert keys == []
    parser.feed("2n")
    parser.feed_and_flush("\x1b")
    parser.feed_and_flush("\x1bp")
    assert reports == ["\x1b[?997;2n"]
    assert [k.key for k in keys] == [Keys.Escape, Keys.Escape, "p"]


@pytest.mark.parametrize("chunk_size", [1, 3, 1000])
def test_pasted_reports_remain_literal_text(chunk_size):
    pasted = "hello\x1b[?997;2n\x1b]11;rgb:f/f/f\x07\nworld"
    data = "\x1b[200~" + pasted + "\x1b[201~\x1b[?997;1n!"
    keys, reports = [], []
    parser = ColorParser(keys.append, lambda m: reports.append(m.group()))
    for i in range(0, len(data), chunk_size):
        parser.feed(data[i:i + chunk_size])
    parser.flush()
    assert [(k.key, k.data) for k in keys] == [(Keys.BracketedPaste, pasted), ("!", "!")]
    assert reports == ["\x1b[?997;1n"]


class Output(DummyOutput):
    def __init__(self):
        self.writes = []

    def write_raw(self, text):
        self.writes.append(text)


@pytest.mark.parametrize("mode,subscribes,owns", [("0", False, False), ("1", True, False), ("2", True, True),
                                                 ("3", True, False), ("4", False, False), ("9", False, False)])
def test_negotiation_and_cleanup_restore_the_original_mode(mode, subscribes, owns):
    original = Vt100Parser(lambda key: None)
    inp, output, changes = SimpleNamespace(vt100_parser=original), Output(), []
    monitor = TerminalTheme(inp, output, changes.append)
    monitor.set_auto(True)
    assert output.writes == ["\x1b[?2031$p"]
    inp.vt100_parser.feed(f"\x1b[?2031;{mode}$y")
    assert ("\x1b[?996n" in output.writes) == subscribes
    assert ("\x1b[?2031h" in output.writes) == owns
    monitor.refresh()
    assert output.writes[-1] == "\x1b]11;?\x1b\\"
    inp.vt100_parser.feed("\x1b]11;rgb:f/f/f\x07")
    assert changes == ["light"]
    monitor.set_auto(False)
    inp.vt100_parser.feed("\x1b[?997;1n\x1b]11;rgb:0/0/0\x07")
    assert changes == ["light"]
    assert ("\x1b[?2031l" in output.writes) == owns
    monitor.set_auto(True)
    assert output.writes.count("\x1b[?2031h") == (2 if owns else 0)
    monitor.close()
    assert inp.vt100_parser is original
    assert output.writes.count("\x1b[?2031l") == (2 if owns else 0)


def test_late_capability_reply_does_not_override_explicit_theme():
    keys, output, changes = [], Output(), []
    inp = SimpleNamespace(vt100_parser=Vt100Parser(keys.append))
    monitor = TerminalTheme(inp, output, changes.append)
    monitor.set_auto(True)
    monitor.set_auto(False)
    inp.vt100_parser.feed("\x1b[?2031;2$y\x1b[?997;2n\x1b]11;rgb:f/f/f\x07")
    assert keys == changes == []
    assert output.writes == ["\x1b[?2031$p"]
    monitor.set_auto(True)
    inp.vt100_parser.feed("\x1b[?997;8n\x1b]11;rgb:bad\x07")
    assert keys == changes == []
    monitor.close()


def configure(tmp_path, theme="auto", api_base="http://127.0.0.1:1"):
    session.save_setting("auth", "none")
    session.save_setting("api_base", api_base)
    session.save_setting("theme", theme)
    session.set_trust(tmp_path, True)
    return session.create(tmp_path, interactive=True)


def test_notifications_preserve_a_draft_and_work_while_a_picker_is_open(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["dark"])
    drv = Driver(configure(tmp_path), tmp_path)
    try:
        drv.send("draft text\x1b[D")
        wait_until(lambda: drv.app.prompt.buffer.cursor_position == 9)
        before = drv.app.prompt.buffer.document
        drv.send("\x1b[?997;2n")
        wait_until(lambda: drv.app.renderer.theme == "light")
        assert drv.app.prompt.buffer.document == before
        drv.send("\x15\x05\x15/theme\r")
        wait_until(lambda: drv.app.asking == "Theme")
        question = tui._questions[-1]
        drv.send("\x1b[?997;1n")
        wait_until(lambda: drv.app.renderer.theme == "dark")
        assert drv.app.asking == "Theme"
        assert question.style.get_attrs_for_style_str("class:dim").color.lower() == "9c9ca1"
        drv.send("\x1b")
        wait_until(lambda: drv.app.asking is None and drv.app.prompt.app.is_running)
        drv.send("/theme light\r")
        wait_until(lambda: drv.app.theme_setting == "light")
        drv.send("\x1b[?997;1nuntouched")
        wait_until(lambda: drv.app.prompt.buffer.text == "untouched")
        assert drv.app.renderer.theme == "light"
        assert drv.app.turns_started == 0
        drv.send("\x15")
        wait_until(lambda: drv.app.prompt.buffer.text == "")
    finally:
        if drv.app.asking:
            drv.send("\x1b")
            wait_until(lambda: drv.app.asking is None)
        drv.send("\x05\x15")
        wait_until(lambda: not drv.app.prompt.buffer.text)
        drv.quit()


def test_auto_requests_fresh_background_without_blocking_or_eating_typeahead(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", [])
    monkeypatch.setattr(style, "ask_background", lambda: pytest.fail("must use the interactive input stream"))
    drv = Driver(configure(tmp_path, "light"), tmp_path)
    try:
        for rgb, expected in [("f/f/f", "light"), ("0/0/0", "dark")]:
            previous = drv.out.count("Theme: auto")
            drv.send("/theme auto\r")
            wait_until(lambda: drv.out.count("Theme: auto") > previous)
            drv.send(f"\x1b]11;rgb:{rgb}\x1b\\draft")
            wait_until(lambda: drv.app.renderer.theme == expected and drv.app.prompt.buffer.text == "draft")
            assert style.detect("auto") == expected
            drv.send("\x15")
            wait_until(lambda: drv.app.prompt.buffer.text == "")
        assert drv.app.turns_started == 0
    finally:
        if drv.app.asking:
            drv.send("\x1b")
            wait_until(lambda: drv.app.asking is None)
        drv.send("\x05\x15")
        wait_until(lambda: not drv.app.prompt.buffer.text)
        drv.quit()


def test_repainting_history_preserves_scroll_selection_search_and_partial_stream(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["dark"])
    with create_pipe_input() as inp:
        log = tui.ScreenLog()
        console = Console(file=log, force_terminal=True, color_system="truecolor", width=100)
        logc = tui.LogConsole(console, log)
        app = ui.Interactive(configure(tmp_path), tmp_path, console=console, pt_input=inp, pt_output=DummyOutput())
        app.log, app.logc = log, logc
        app.renderer.logc, app.renderer.live_blocks = logc, True
        app.prompt = app.make_prompt()
        app.banner()
        for n in range(40):
            app.renderer.info(Text(f"history {n}", style="dim"))
        app.renderer.reply("```python\nprint('hello')\n```\n[link](https://example.com)")
        app.renderer.write("unfinished stream", "text")
        app.prompt.buffer.document = Document("unfinished draft", 4, SelectionState(2))
        log.view(12)
        log.scroll(20)
        log.view(12)
        log.sel = ((log.top, 0), (log.top, 5))
        log.query, log.found = "history", (log.top, 2)
        old = list(log.lines)
        state = (app.prompt.buffer.document, log.top, log.offset, log.sel, log.query, log.found)
        stack_size = len(console._theme_stack._entries)
        for name in ("light", "dark", "light"):
            app.terminal_appearance(name)
            log.view(12)
            assert (app.prompt.buffer.document, log.top, log.offset, log.sel, log.query, log.found) == state
            assert app.renderer.partial == "unfinished stream"
            assert app.agent.items == []
            assert len(console._theme_stack._entries) == stack_size
        assert log.lines != old
        assert [re.sub(r"\x1b\[[0-9;]*m", "", s) for s in log.lines] == [
            re.sub(r"\x1b\[[0-9;]*m", "", s) for s in old]
        assert "38;2;102;102;107" in "".join(log.lines)
        assert "38;2;156;156;161" not in "".join(log.lines)
        assert console.get_style("dim").color.triplet.hex == style.PALETTES["light"]["dim"].lower()
        monkeypatch.setattr(logc, "redraw_from", lambda *a, **kw: pytest.fail("duplicate report must not repaint"))
        app.terminal_appearance("light")


class ColorTerminal(Pty):
    """Answer the actual CLI's queries; no graphical terminal or model service is required."""

    def __init__(self, *args, notifications, **kwargs):
        self.background = "dark"
        self.notifications = notifications
        self.background_queries = []
        super().__init__(*args, **kwargs)

    def _read(self):
        pending = b""
        query = re.compile(rb"\x1b\]11;\?\x1b\\|\x1b\[6n|\x1b\[\?2031\$p|\x1b\[\?996n")
        while True:
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                return
            if not chunk:
                return
            with self._lock:
                self._buf += chunk
            pending += chunk
            end = 0
            for match in query.finditer(pending):
                end = match.end()
                if match.group() == b"\x1b[6n":
                    answer = "\x1b[1;1R"
                elif match.group() == b"\x1b[?2031$p":
                    answer = f"\x1b[?2031;{2 if self.notifications else 0}$y"
                elif match.group() == b"\x1b[?996n":
                    answer = f"\x1b[?997;{1 if self.background == 'dark' else 2}n"
                else:
                    self.background_queries.append(self.background)
                    rgb = "ffff/ffff/ffff" if self.background == "light" else "0000/0000/0000"
                    answer = f"\x1b]11;rgb:{rgb}\x1b\\"
                os.write(self.master, answer.encode())
            pending = pending[end:][-64:]


@pytest.mark.parametrize("notifications", [False, True])
def test_fullscreen_cli_follows_or_rechecks_background_and_restores_terminal(tmp_path, isolated_home, notifications):
    configure(tmp_path)
    term = ColorTerminal([], tmp_path, environment(tmp_path, isolated_home, COLORTERM="truecolor",
                                                 PROMPT_TOOLKIT_COLOR_DEPTH="DEPTH_24_BIT"),
                         notifications=notifications)
    try:
        term.wait_for("Ask anything")
        assert term.background_queries == ["dark"]
        if notifications:
            wait_until(lambda: term.mode(2031) is True)
            term.send("draft remains")
            term.wait_for("draft remains")
        start = len(term.raw)
        term.background = "light"
        if notifications:
            term.send("\x1b[?997;2n")
        else:
            term.send("/theme auto\r")
            wait_until(lambda: term.background_queries == ["dark", "light"])
        wait_until(lambda: "38;2;102;102;107" in term.raw[start:], what="light palette in the real screen")
        if notifications:
            start = len(term.raw)
            term.send("\x0c")
            wait_until(lambda: "draft remains" in term.raw[start:])
            term.send("\x15")
        term.send("\x04")
        assert term.wait_exit() == 0
        assert term.mode(2031) is (False if notifications else None)
        assert term.mode(1049) is False
        assert termios.tcgetattr(term.master)[3] & (termios.ICANON | termios.ECHO) == termios.ICANON | termios.ECHO
        assert "Traceback" not in term.text
        assert all(fragment not in term.text for fragment in ("997;", "2031;", "11;rgb:"))
    finally:
        term.close()


def test_exit_on_exception_disables_notifications_and_restores_parser(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["dark"])
    with create_pipe_input() as inp:
        original, output = inp.vt100_parser, Output()
        app = ui.Interactive(configure(tmp_path), tmp_path, console=Console(file=io.StringIO()),
                             pt_input=inp, pt_output=output)

        def fail(patch_stdout):
            inp.vt100_parser.feed("\x1b[?2031;2$y")
            assert output.writes[-2:] == ["\x1b[?2031h", "\x1b[?996n"]
            raise RuntimeError("test failure")

        monkeypatch.setattr(app, "loop", fail)
        with pytest.raises(RuntimeError, match="test failure"):
            app.run()
        assert output.writes[-1] == "\x1b[?2031l"
        assert inp.vt100_parser is original


def test_no_response_keeps_the_current_palette_and_input_usable(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["dark"])
    drv = Driver(configure(tmp_path, "light"), tmp_path)
    try:
        drv.send("/theme auto\r")
        wait_until(lambda: "Theme: auto" in drv.out)
        drv.send("no terminal response")
        wait_until(lambda: drv.app.prompt.buffer.text == "no terminal response")
        assert drv.app.renderer.theme == "light" and drv.app.turns_started == 0
    finally:
        drv.send("\x05\x15")
        wait_until(lambda: not drv.app.prompt.buffer.text)
        drv.quit()


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_explicit_theme_at_startup_never_subscribes(tmp_path, isolated_home, theme):
    configure(tmp_path, theme)
    term = ColorTerminal([], tmp_path, environment(tmp_path, isolated_home), notifications=True)
    try:
        term.wait_for("Ask anything")
        term.send("\x1b[?997;2ndraft")
        term.wait_for("draft")
        assert term.background_queries == []
        assert "\x1b[?2031$p" not in term.raw and term.mode(2031) is None
        term.send("\x15\x04")
        assert term.wait_exit() == 0
        assert "997;" not in term.text
    finally:
        term.close()


def test_plain_text_output_and_non_vt_input_do_not_send_terminal_queries():
    original = Vt100Parser(lambda key: None)
    inp, output = SimpleNamespace(vt100_parser=original), io.StringIO()
    monitor = TerminalTheme(inp, PlainTextOutput(output), lambda theme: None)
    monitor.set_auto(True)
    monitor.refresh()
    monitor.close()
    assert output.getvalue() == "" and inp.vt100_parser is original
    dummy = Output()
    monitor = TerminalTheme(object(), dummy, lambda theme: None)
    monitor.set_auto(True)
    monitor.refresh()
    monitor.close()
    assert dummy.writes == []


def test_appearance_changes_while_the_model_works_do_not_interrupt_or_send_a_message(tmp_path, monkeypatch):
    monkeypatch.setattr(style, "_asked", ["dark"])
    entered, release = threading.Event(), threading.Event()

    def reply(body):
        entered.set()
        assert release.wait(10)
        return [say("finished")]

    srv = FakeResponses([reply])
    drv = Driver(configure(tmp_path, api_base=srv.url), tmp_path)
    try:
        drv.send("work\r")
        assert entered.wait(10)
        drv.send("next draft")
        wait_until(lambda: drv.app.prompt.buffer.text == "next draft")
        for scheme, theme in [(2, "light"), (1, "dark"), (2, "light")]:
            drv.send(f"\x1b[?997;{scheme}n")
            wait_until(lambda: drv.app.renderer.theme == theme)
            assert drv.app.busy and drv.app.prompt.buffer.text == "next draft"
        release.set()
        drv.wait_idle()
        assert len(srv.requests) == 1 and drv.app.turns_started == 1
        assert "finished" in drv.out and drv.app.prompt.buffer.text == "next draft"
    finally:
        release.set()
        drv.wait_idle()
        drv.send("\x05\x15")
        wait_until(lambda: not drv.app.prompt.buffer.text)
        drv.quit()
        srv.close()


@pytest.mark.parametrize("data", ["普通文字\x1b[A\x1b[Dend", "\x1b[1;1R\x1b[<0;2;3M", "\x1b[13;2u\x1b[3~",
                                  "\x1b]8;link\x07\x1bp", "\x1b[200~pasted text\x1b[201~"])
def test_other_keyboard_mouse_and_cursor_input_is_unchanged(data):
    for split in range(len(data) + 1):
        keys, expected = [], []
        parser = ColorParser(keys.append, lambda match: pytest.fail("not a color report"))
        baseline = Vt100Parser(expected.append)
        for current in (parser, baseline):
            current.feed(data[:split])
            current.feed(data[split:])
            current.flush()
        assert [(k.key, k.data) for k in keys] == [(k.key, k.data) for k in expected]
