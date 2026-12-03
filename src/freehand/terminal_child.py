"""Acquire the PTY in a fresh interpreter, not a preexec_fn inside the threaded web server."""
from __future__ import annotations

import os
import sys


def main() -> None:
    import fcntl
    import termios
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    shell = sys.argv[-1]
    os.execv(shell, [shell, "-i"])


if __name__ == "__main__":
    main()
