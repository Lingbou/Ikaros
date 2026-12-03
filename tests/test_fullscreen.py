"""The interactive session as a person runs it: its own process on a full screen in a pseudo-terminal."""
from __future__ import annotations

import re

import pytest

from fakes import FakeResponses, say
from freehand import session
from pty_driver import Pty, environment


@pytest.fixture
def started(tmp_path, isolated_home):
    work = tmp_path / "work"
    work.mkdir()
    srv = FakeResponses([[say("hello " * 60)]])
    session.save_setting("api_base", srv.url)
    session.set_trust(work, True)
    term = Pty([], work, environment(tmp_path, isolated_home, OPENAI_API_KEY="sk-test"))
    try:
        yield term
    finally:
        term.close()
        srv.close()


def test_quitting_gives_the_terminal_back_as_it_was(started):
    # Left as the full screen sets them, the shell afterwards cuts every long line at the edge (no wrapping) or
    # prints mouse movements as text.
    started.wait_for("Ask anything")
    started.send("hi\r")
    started.wait_for("Worked for")                         # Ctrl-D quits only once the turn is over
    started.send("\x04")
    assert started.wait_exit() == 0
    assert started.mode(1049) is False                      # the alternate screen is left
    assert started.mode(7) is True                          # lines wrap again
    assert started.mode(25) is not False                    # the cursor shows
    for mouse in (1000, 1003, 1006):
        assert started.mode(mouse) is not True
    assert started.mode(2004) is not True                   # bracketed paste is off
    assert "Session saved" in started.text and "--resume " in started.text
    # what was said stays in the scrollback, written out once the alternate screen is gone
    after = re.sub(r"\x1b\[[0-9;?]*[@-~]", "", started.raw.rsplit("\x1b[?1049l", 1)[-1])
    assert "› hi" in after and "hello hello" in after and after.index("hello") < after.index("Session saved")


def test_shortcuts_can_be_paged_in_a_small_terminal(tmp_path, isolated_home):
    session.set_trust(tmp_path, True)
    session.save_setting("auth", "none")
    session.save_setting("api_base", "http://127.0.0.1:1")
    session.save_setting("theme", "dark")
    term = Pty([], tmp_path, environment(tmp_path, isolated_home), cols=40, rows=12)
    try:
        term.wait_for("Ask anything")
        # A full redraw makes text contiguous in the PTY stream instead of cursor-positioned patches.
        term.send("?\x0c")
        term.wait_for("1/3 · ↑↓ more · esc close")
        term.send("\x1b[6~\x0c")
        term.wait_for("2/3")
        term.send("\x1b[B\x0c")
        term.wait_for("3/3")
        term.wait_for("ctrl+d")
        term.send("\x1b")
        term.send("\x04")
        assert term.wait_exit() == 0
        assert term.mode(1049) is False and term.mode(7) is True
    finally:
        term.close()


def test_small_terminal_setup_reaches_every_choice_and_shows_how_to_cancel(tmp_path, isolated_home):
    session.set_trust(tmp_path, True)
    session.save_setting("theme", "dark")
    term = Pty([], tmp_path, environment(tmp_path, isolated_home), cols=40, rows=12)
    try:
        term.wait_for("Set up Freehand")
        term.wait_for("esc cancel")
        term.send("\x1b[B" * 3)
        term.wait_for("❯ Another service")
        term.send("\x1b")
        term.wait_for("Ask anything")
        term.send("\x04")
        assert term.wait_exit() == 0 and "Traceback" not in term.text
    finally:
        term.close()


def test_a_task_after_freehand_is_the_first_message(tmp_path, isolated_home):
    # `freehand "fix the test"`, as `claude "..."` starts: the session opens and the message is sent at once.
    work = tmp_path / "work"
    work.mkdir()
    srv = FakeResponses([[say("on it")]])
    session.save_setting("api_base", srv.url)
    session.set_trust(work, True)
    term = Pty(["--effort", "low", "fix the failing test"], work,
               environment(tmp_path, isolated_home, OPENAI_API_KEY="sk-test"))
    try:
        term.wait_for("on it")
        term.wait_for("Worked for")
        term.wait_for("Ask anything")
        term.send("\x04")
        assert term.wait_exit() == 0
    finally:
        term.close()
        srv.close()
    sent = srv.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith("fix the failing test") and srv.requests[0]["reasoning"]["effort"] == "low"


@pytest.mark.parametrize("argv, rest, first", [
    (["fix it"], [], "fix it"),
    (["--model", "m", "fix it"], ["--model", "m"], "fix it"),
    (["-c", "go on"], ["-c"], "go on"),
    (["sessions", "--all"], ["sessions", "--all"], None),
    (["--resume", "2026"], ["--resume", "2026"], None),
    (["-p", "task"], ["-p", "task"], None),
])
def test_the_first_word_that_is_no_command_is_the_message(argv, rest, first):
    from freehand import cli
    assert cli.first_message(argv, {"sessions", "login", "web"}) == (rest, first)
