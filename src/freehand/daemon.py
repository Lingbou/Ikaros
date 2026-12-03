"""The browser interface's server kept running in the background, for the desktop app.

Quitting the app (or closing its window) leaves the server, and every turn running in it, going; opening the app
again finds the server through ~/.freehand/web.json and shows the same page. The server ends by itself once nothing
has run in it and no page has been open for IDLE_S. A server of an older build is replaced when it is idle, and
kept (and used) while it is working, so an update never cuts a running turn.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from freehand.runtime import auth

# a server with nothing running and no page open this long ends (FREEHAND_WEB_IDLE_S: for tests)
IDLE_S = float(os.environ.get("FREEHAND_WEB_IDLE_S") or 600)
START_TIMEOUT_S = 45.0


def state_path() -> Path:
    return auth.home() / "web.json"


def build_id() -> str:
    """What this installation's code is: changes with any file of the package, unlike the version number."""
    if os.environ.get("FREEHAND_WEB_BUILD"):          # for tests: two builds without two installations
        return os.environ["FREEHAND_WEB_BUILD"]
    root = Path(__file__).resolve().parent
    h = hashlib.sha256()
    if getattr(sys, "frozen", False):
        with open(sys.executable, "rb") as binary:
            for block in iter(lambda: binary.read(1_000_000), b""):
                h.update(block)
    for p in sorted(root.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc",):
            h.update(str(p.relative_to(root)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def read_state() -> dict[str, Any] | None:
    try:
        state = json.loads(state_path().read_text(encoding="utf-8"))
        return state if isinstance(state, dict) and state.get("url") and state.get("token") else None
    except (FileNotFoundError, ValueError):
        return None


def _call(state: dict[str, Any], path: str, body: dict[str, Any] | None = None, timeout: float = 3.0) -> Any:
    base = state["url"].split("/?", 1)[0]
    req = urllib.request.Request(base + path, data=None if body is None else json.dumps(body).encode(),
                                 method="GET" if body is None else "POST",
                                 headers={"Authorization": f"Bearer {state['token']}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def ping(state: dict[str, Any]) -> dict[str, Any] | None:
    """The running server's answer (its build, whether it works), or None when nothing answers there."""
    try:
        return _call(state, "/api/ping")
    except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
        return None


def ensure(cwd: Path) -> dict[str, Any]:
    """The address of a background server of this build, started when there is none. {"url", "version", "reused",
    "stale"}: stale when an older build is kept because something is running in it."""
    from freehand import __version__
    build = build_id()
    state = read_state()
    answer = ping(state) if state else None
    if answer is not None:
        if answer.get("build") == build:
            return {"url": state["url"], "version": __version__, "reused": True, "stale": False}
        if answer.get("busy"):
            return {"url": state["url"], "version": answer.get("version"), "reused": True, "stale": True}
        # Older servers can exit before the shutdown response finishes arriving.
        try:                                              # idle and out of date: replaced
            _call(state, "/api/shutdown", {})
        except (OSError, ValueError, urllib.error.URLError, http.client.HTTPException):
            pass
        end = time.time() + 10
        while time.time() < end and ping(state) is not None:
            time.sleep(0.1)
    auth.home().mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = auth.home() / "web.log"
    try:
        if log_path.exists() and log_path.stat().st_size > 5_000_000:
            os.replace(log_path, auth.home() / "web.log.1")
    except OSError:
        pass
    log_fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(log_fd, "ab") as log:
        prefix = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, "-m", "freehand"]
        subprocess.Popen([*prefix, "web", "--daemon"], cwd=str(cwd), stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True)   # its own session: it outlives the app
    end = time.time() + START_TIMEOUT_S
    while time.time() < end:
        state = read_state()
        if state and state.get("build") == build and ping(state) is not None:
            return {"url": state["url"], "version": __version__, "reused": False, "stale": False}
        time.sleep(0.1)
    detail = ""
    try:
        tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
        if tail:
            detail = ": " + " | ".join(tail)
    except OSError:
        pass
    raise RuntimeError(f"the background server did not start; see {log_path}{detail}")


def serve(cwd: Path) -> int:
    """Run as the background server: say where in web.json (readable by this account only), end when idle."""
    from freehand import __version__, server
    httpd, hub = server.make_server(cwd, 0)
    build = build_id()
    hub.build = build
    state = {"url": server.address(httpd, hub), "token": hub.token, "pid": os.getpid(), "build": build,
             "version": __version__, "started": time.time()}
    path = state_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(state))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    os.chmod(path, 0o600)

    def watch() -> None:
        while True:
            time.sleep(min(30.0, IDLE_S / 4))
            if hub.idle_for() >= IDLE_S:
                httpd.shutdown()
                return
    threading.Thread(target=watch, name="freehand-idle", daemon=True).start()
    hub.on_shutdown = lambda: threading.Thread(target=httpd.shutdown, daemon=True).start()
    import signal
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=httpd.shutdown, daemon=True).start())
    try:
        httpd.serve_forever()
    finally:
        for c in list(hub.controllers.values()):         # stop what is running so every transcript is left closed
            c.interrupt()
        for c in list(hub.controllers.values()):
            if c.worker:
                c.worker.join(15)
        httpd.server_close()
        current = read_state()
        if current and current.get("pid") == os.getpid():
            path.unlink(missing_ok=True)
    return 0
