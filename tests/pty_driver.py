"""Run `freehand` as a person does: its own process in a pseudo-terminal, so it takes the full screen. repl_driver
hands the UI a console and so never reaches that mode; what a terminal is left in afterwards only shows here."""
from __future__ import annotations

import fcntl
import os
import re
import struct
import subprocess
import sys
import termios
import threading
import time
from pathlib import Path


class Pty:
    def __init__(self, args: list[str], cwd: Path, env: dict[str, str], cols: int = 100, rows: int = 30) -> None:
        master, slave = os.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        self.master = master
        self.proc = subprocess.Popen([sys.executable, "-m", "freehand", *args], cwd=cwd, env=env, stdin=slave,
                                     stdout=slave, stderr=slave, start_new_session=True, close_fds=True)
        os.close(slave)
        self._buf = bytearray()
        self._lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                chunk = os.read(self.master, 65536)
            except OSError:
                return
            if not chunk:
                return
            with self._lock:
                self._buf += chunk
            if b"\x1b[6n" in chunk:              # answer prompt_toolkit's cursor position query as a terminal would
                os.write(self.master, b"\x1b[1;1R")

    @property
    def raw(self) -> str:
        with self._lock:
            return self._buf.decode("utf-8", "replace")

    @property
    def text(self) -> str:
        """The output without escape sequences, for looking for words in it."""
        return re.sub(r"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78]",
                      "", self.raw)

    def send(self, keys: str) -> None:
        os.write(self.master, keys.encode())

    def wait_for(self, words: str, timeout: float = 20.0) -> None:
        end = time.time() + timeout
        while time.time() < end:
            if words in self.text:
                return
            if self.proc.poll() is not None:
                break
            time.sleep(0.05)
        raise AssertionError(f"{words!r} did not appear; the screen had:\n{self.text[-3000:]}")

    def wait_exit(self, timeout: float = 20.0) -> int:
        try:
            return self.proc.wait(timeout)
        finally:
            time.sleep(0.2)                     # the reader drains what was written last

    def close(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        try:
            os.close(self.master)
        except OSError:
            pass

    def mode(self, number: int) -> bool | None:
        """Whether the program left DEC private mode *number* set (h) or reset (l), by the last time it said."""
        found = re.findall(r"\x1b\[\?([0-9;]+)([hl])", self.raw)
        last = None
        for nums, act in found:
            if str(number) in nums.split(";"):
                last = act == "h"
        return last


def environment(home: Path, freehand_home: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    env.update(HOME=str(home), FREEHAND_HOME=str(freehand_home), TERM="xterm-256color", LANG="en_US.UTF-8",
               PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"), **extra)
    env.pop("NO_COLOR", None)
    return env
