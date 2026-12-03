"""Drive the interactive UI from a test: it runs in its own thread, keys are sent over a pipe, and the test waits
for the model to go idle between steps."""
from __future__ import annotations

import io
import threading
import time

from prompt_toolkit.input import create_pipe_input
from prompt_toolkit.output import DummyOutput
from rich.console import Console

from freehand import ui


def wait_until(cond, timeout=20.0, what="condition"):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {what}")


class Driver:
    def __init__(self, session_dir, cwd, width=120):
        self._pipe = create_pipe_input()
        self.inp = self._pipe.__enter__()
        self.buf = io.StringIO()
        self.app = ui.Interactive(session_dir, cwd, console=Console(file=self.buf, force_terminal=False, width=width),
                                  pt_input=self.inp, pt_output=DummyOutput())
        self.rc = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        wait_until(lambda: self.app.prompt is not None and self.app.prompt.app.is_running, what="the prompt")

    def _run(self):
        self.rc = self.app.run()

    @property
    def out(self):
        return self.buf.getvalue()

    def send(self, keys):
        self.inp.send_text(keys)

    def turn(self, text, timeout=20.0):
        """Send a message and wait for the model's turn (and any queued follow-ups) to finish."""
        started = self.app.turns_started
        self.send(text + "\r")
        wait_until(lambda: self.app.turns_started > started, timeout, "the turn to start")
        self.wait_idle(timeout)

    def wait_idle(self, timeout=20.0):
        wait_until(lambda: not self.app.busy and not (self.app.worker and self.app.worker.is_alive()), timeout, "idle")
        wait_until(lambda: self.app.prompt.app.is_running, timeout, "the prompt to return")

    def quit(self):
        self.send("\x04")
        self.thread.join(20)
        self._pipe.__exit__(None, None, None)
        assert self.rc == 0, f"exit code {self.rc}"
