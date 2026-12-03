"""Real headless Chromium E2E + state-machine fuzz tests against `freehand web` + scripted FakeResponses.

Zero external dependencies: drives Chromium via Chrome DevTools Protocol using our own stdlib wsclient.py.
"""
from __future__ import annotations

import base64
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from fakes import FakeResponses, call, say
from freehand import server, session
from freehand.runtime import providers, wsclient


def _find_chrome() -> str | None:
    candidates = [
        os.environ.get("FREEHAND_CHROME") or "",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("google-chrome-stable") or "",
        shutil.which("chromium") or "",
        shutil.which("chromium-browser") or "",
    ]
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


class CDPPage:
    """Minimal synchronous Chrome DevTools Protocol client over stdlib wsclient.WebSocket."""

    live = set()

    def __init__(self, chrome: str) -> None:
        self.user_dir = tempfile.mkdtemp(prefix="freehand-cdp-")
        args = [chrome, "--headless=new", "--remote-debugging-port=0", "--remote-allow-origins=*",
                f"--user-data-dir={self.user_dir}", "--no-first-run", "--no-default-browser-check",
                "--disable-gpu", "--disable-extensions", "--window-size=1280,860",
                # Linux headless runners have no pointer device and default to (hover: none); emulate desktop pointer
                # unless a test explicitly enables touch emulation.
                "--blink-settings=primaryHoverType=2,availableHoverTypes=2,"
                "primaryPointerType=4,availablePointerTypes=4"]
        # Ubuntu 24.04 AppArmor blocks unprivileged user namespaces on CI runners unless sandbox is disabled.
        if sys.platform.startswith("linux") and (os.environ.get("CI") or os.environ.get("FREEHAND_CHROME_NO_SANDBOX")):
            args.extend(["--no-sandbox", "--disable-dev-shm-usage"])
        args.append("about:blank")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            ws_url = self._wait_ws_url()
            self.ws = wsclient.WebSocket(ws_url, {}, timeout=45.0)
            self.seq = 0
            self.actions = []
            self.exceptions: list[str] = []
            self.console_errors: list[str] = []
            self.call("Runtime.enable")
            self.call("Page.enable")
            self.call("Log.enable")
            # CI macOS runners default to Reduce Motion; opt into normal motion unless a test emulates otherwise.
            self.call("Emulation.setEmulatedMedia", {
                "features": [{"name": "prefers-reduced-motion", "value": "no-preference"}],
            })
            self.live.add(self)
        except Exception:
            self.close()
            raise

    def _wait_ws_url(self) -> str:
        # Chrome writes DevToolsActivePort inside user-data-dir once listening.
        port_file = Path(self.user_dir) / "DevToolsActivePort"
        deadline = time.time() + 30.0
        port = 0
        while time.time() < deadline:
            if port_file.is_file():
                lines = port_file.read_text(encoding="utf-8", errors="replace").splitlines()
                if lines and lines[0].strip().isdigit():
                    port = int(lines[0].strip())
                    break
            if self.proc.poll() is not None:
                err = self.proc.stderr.read().decode("utf-8", "replace") if self.proc.stderr else ""
                raise RuntimeError(f"Chrome exited early: {err[:500]}")
            time.sleep(0.05)
        if not port:
            raise RuntimeError("Chrome did not write DevToolsActivePort")
        deadline = time.time() + 10.0
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=2) as r:
                    targets = json.loads(r.read())
                for t in targets:
                    if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                        return str(t["webSocketDebuggerUrl"])
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.05)
        raise RuntimeError("Chrome page target did not appear")

    def _handle_event(self, msg: dict[str, Any]) -> None:
        m = msg.get("method")
        p = msg.get("params") or {}
        if m == "Runtime.exceptionThrown":
            details = p.get("exceptionDetails") or {}
            exc = details.get("exception") or {}
            self.exceptions.append(str(exc.get("description") or details.get("text") or details))
        elif m == "Runtime.consoleAPICalled" and p.get("type") == "error":
            args = [str(a.get("value") or a.get("description") or "") for a in p.get("args") or []]
            self.console_errors.append(" ".join(args))

    def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self.seq += 1
        wanted = self.seq
        self.ws.send_json({"id": wanted, "method": method, "params": params or {}})
        while True:
            msg = self.ws.recv_json()
            if not isinstance(msg, dict):
                continue
            if "id" not in msg:
                self._handle_event(msg)
                continue
            if msg.get("id") == wanted:
                if msg.get("error"):
                    raise RuntimeError(f"CDP {method} failed: {msg['error']}")
                return dict(msg.get("result") or {})

    def navigate(self, url: str) -> None:
        self.call("Page.navigate", {"url": url})
        self.wait_for("document.readyState === 'complete' && Boolean(document.getElementById('app'))")

    def set_viewport(self, width: int, height: int) -> None:
        self.call("Emulation.setDeviceMetricsOverride", {
            "width": width, "height": height, "deviceScaleFactor": 1, "mobile": width < 600,
        })
        self.eval("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))")

    def eval(self, expr: str) -> Any:
        res = self.call("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
        if res.get("exceptionDetails"):
            raise AssertionError(f"JS eval error: {res['exceptionDetails']}")
        return (res.get("result") or {}).get("value")

    def wait_for(self, expr: str, timeout: float = 15.0) -> Any:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                val = self.eval(expr)
            except RuntimeError as exc:
                msg = str(exc)
                if any(s in msg for s in ("Inspected target navigated", "Execution context was destroyed",
                                          "Cannot find context")):
                    time.sleep(0.08)
                    continue
                raise
            if val:
                return val
            time.sleep(0.08)
        page = self.eval("[document.getElementById('notice')?.textContent || '', document.activeElement?.id || '']")
        raise AssertionError(f"timed out waiting for: {expr} (notice, focus: {page}; JS errors: {self.exceptions})")

    def capture_failure(self, directory: str, name: str) -> None:
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        stem = re.sub(r"[^\w.-]", "_", name)[-180:]
        shot = self.call("Page.captureScreenshot", {"format": "png"})
        (folder / f"{stem}.png").write_bytes(base64.b64decode(shot["data"]))
        # Record structure and actions, never field values, storage, URLs or request headers.
        state = self.eval("""(() => {
          const box = n => {const r = n.getBoundingClientRect(); return [r.x, r.y, r.width, r.height]};
          const active = document.activeElement;
          return {viewport: [innerWidth, innerHeight], focus: [active?.tagName, active?.id],
            menus: [...document.querySelectorAll('.pop')].map(box),
            dialogs: [...document.querySelectorAll('dialog[open]')].map(box)};
        })()""")
        state["actions"] = self.actions
        state["exception_count"] = len(self.exceptions)
        (folder / f"{stem}.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    def close(self) -> None:
        self.live.discard(self)
        try:
            self.ws.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            self.proc.kill()
        shutil.rmtree(self.user_dir, ignore_errors=True)


@pytest.fixture()
def chrome_page(chrome_binary):
    page = CDPPage(chrome_binary)
    try:
        yield page
    finally:
        page.close()


def test_web_e2e_settings_inline_key_and_a_command_that_runs_without_a_question(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([
        [call("bash", 1, command="echo e2e-ok > ran.txt")],
        [say("Here is **bold** and [link https://a.test](https://b.test).")],
    ])
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.save_setting("api_base", srv.url)
        session.set_trust(tmp_path, True)
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview && view.overview.version)")

        # 1. Open Settings, test repeated open (no InvalidStateError!), inline API key & More providers
        chrome_page.eval("document.getElementById('settings').click()")
        chrome_page.wait_for("document.getElementById('dialog').open")
        chrome_page.eval("void openSettings('account')")            # calling while already open must not throw
        # Nothing works yet, so Models opens on adding a connection: DeepSeek, its key pasted, made the default
        chrome_page.wait_for("Boolean(document.querySelector('#dialog .service-tile[data-service=deepseek]'))")
        chrome_page.eval("document.querySelector('#dialog .service-tile[data-service=deepseek]').click()")
        chrome_page.wait_for("Boolean(document.querySelector('#dialog input[type=password]'))")
        chrome_page.eval("""(() => {
            document.querySelector('#dialog input[type=password]').value = 'sk-deepseek-test';
            [...document.querySelectorAll('#dialog button.ink')].find(b => b.textContent === 'Add connection').click();
        })()""")
        chrome_page.wait_for(
            "[...document.querySelectorAll('#dialog .model-conn')]"
            ".some(c => c.textContent.includes('DeepSeek') && c.textContent.includes('Ready'))"
        )
        # The added connection is the default; point back to FakeResponses for step 3.
        assert session.load_settings().get("provider") == providers.CHAT
        assert "deepseek" in (session.load_settings().get("api_base") or "")
        session.set_default_provider(providers.RESPONSES)
        session.save_setting("api_base", srv.url)

        # 2. The defaults have nothing about a sandbox, and the composer has no permissions chip
        chrome_page.eval("""(() => {
            const tab = [...document.querySelectorAll('#dialog nav button')]
                .find(b => b.dataset.tab === 'defaults');
            tab.click();
        })()""")
        chrome_page.wait_for("document.querySelector('#dialog .pane').textContent.includes('Conversation')")
        assert "andbox" not in chrome_page.eval("document.querySelector('#dialog .pane').textContent")
        assert chrome_page.eval("document.getElementById('perm')") is None
        chrome_page.eval("document.getElementById('dialog').close()")

        # 3. Send a message: the model's command runs without a question, and the reply is rendered
        chrome_page.eval("""(() => {
            const inp = document.getElementById('input');
            inp.value = 'please run echo';
            inp.dispatchEvent(new Event('input'));
            document.getElementById('composer').requestSubmit();
        })()""")
        chrome_page.wait_for(
            "view.state && !view.state.busy && document.querySelectorAll('.say:not(.think)').length >= 1 "
            "&& !view.paced.size",                    # the reply has flowed in to its end
            timeout=15,
        )
        assert (tmp_path / "ran.txt").read_text() == "e2e-ok\n"
        # Verify nested-link fix in real rendered DOM (only 1 <a> inside the reply)
        link_count = chrome_page.eval("document.querySelectorAll('.say:not(.think) a').length")
        assert link_count == 1
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
        assert not chrome_page.console_errors, f"Console errors: {chrome_page.console_errors}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_state_machine_fuzz_invariants(tmp_path, isolated_home, chrome_page):
    """Randomized UI stress across multiple sessions: switch, send, open/close drawers & settings, reload, stop."""
    replies = [[say(f"reply-{i}")] for i in range(60)]
    srv = FakeResponses(replies)
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.save_setting("api_base", srv.url)
        session.set_trust(tmp_path, True)
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview)")

        # Create 3 sessions via API so fuzz can bounce between them rapidly
        sids = [hub.create(tmp_path).dir.name for _ in range(3)]
        rng = random.Random(42)
        for step in range(30):
            action = rng.choice(["open", "send", "settings", "drawer", "search", "escape", "new"])
            if action == "open":
                sid = rng.choice(sids)
                chrome_page.eval(f"void guard(openSession)({sid!r})")
            elif action == "send":
                chrome_page.eval(f"""(() => {{
                    if (document.getElementById('dialog').open) document.getElementById('dialog').close();
                    const inp = document.getElementById('input');
                    inp.value = 'fuzz step {step}';
                    inp.dispatchEvent(new Event('input'));
                    document.getElementById('composer').requestSubmit();
                }})()""")
            elif action == "settings":
                chrome_page.eval("void openSettings('defaults')")
                time.sleep(0.05)
                chrome_page.eval(
                    "if (document.getElementById('dialog').open) document.getElementById('dialog').close()"
                )
            elif action == "drawer":
                chrome_page.eval("if (view.session) void showContext()")
                time.sleep(0.05)
                chrome_page.eval("closeDrawer()")
            elif action == "search":
                chrome_page.eval("search(true); document.getElementById('find').value = 'fuzz'; "
                                 "document.getElementById('find').dispatchEvent(new Event('input')); search(false);")
            elif action == "escape":
                chrome_page.eval(
                    "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))"
                )
            elif action == "new":
                chrome_page.eval("clearSession()")
            time.sleep(0.04)

        # Wait for all backend sessions to go idle, then verify DOM invariants on each session
        deadline = time.time() + 20.0
        while time.time() < deadline and hub.busy():
            time.sleep(0.1)
        assert not hub.busy(), [(c.busy, bool(c.retry), c.agent.meta.get("model_calls"),
                                 c._last_snap.is_set() if c._last_snap else None)
                                for c in hub.controllers.values()]
        for sid in sids:
            chrome_page.eval(f"openSession({sid!r})")
            chrome_page.wait_for(f"view.session === {sid!r} && view.state && !view.state.busy", timeout=10)
            live_left = chrome_page.eval("document.querySelectorAll('.turn.live').length")
            assert live_left == 0, f"stale .turn.live spinner left on idle session {sid}"
            # No duplicate turn indices in DOM
            ns = chrome_page.eval("[...document.querySelectorAll('.you[data-n]')].map(n => n.dataset.n)")
            assert len(ns) == len(set(ns)), f"duplicate user turn bubbles on {sid}: {ns}"

        assert not chrome_page.exceptions, f"JS exceptions during fuzz: {chrome_page.exceptions}"
        assert not chrome_page.console_errors, f"Console errors during fuzz: {chrome_page.console_errors}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_sse_last_event_id_replays_missed_events_without_full_reload(tmp_path, isolated_home):
    httpd, hub = server.make_server(tmp_path, 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        c.emit({"type": "text", "delta": "part-1"})
        seq1 = c.seq
        c.emit({"type": "text", "delta": "part-2"})
        c.emit({"type": "text", "delta": "part-3"})

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/sessions/{c.dir.name}/events",
            headers={"Authorization": f"Bearer {hub.token}", "Last-Event-ID": str(seq1)},
        )
        got: list[dict[str, Any]] = []
        with urllib.request.urlopen(req, timeout=5) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:"):
                    got.append(json.loads(line[5:].strip()))
                    if len(got) >= 3:
                        break
        assert got[0]["type"] == "hello" and got[0]["resumed"] is True
        assert [e["delta"] for e in got[1:]] == ["part-2", "part-3"]
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_web_e2e_stress_session_scroll_ime_and_responsive_layout(tmp_path, isolated_home, chrome_page):
    """Hell-mode offline stress fixture: 25 heavy turns, wide tables, long URLs, scroll stickiness, IME & viewports."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.set_trust(tmp_path, True)
        c = hub.create(tmp_path)
        wide_head = "| " + " | ".join(f"Col{i}" for i in range(15)) + " |"
        wide_sep = "| " + " | ".join("---" for _ in range(15)) + " |"
        wide_row = "| " + " | ".join(f"中文数据_{i}_longvalue" for i in range(15)) + " |"
        long_url = "https://example.test/" + ("segment-" * 30)
        heavy_md = (
            f"第 {{i}} 轮回复 🚀\n\n{wide_head}\n{wide_sep}\n{wide_row}\n\n"
            f"超长链接：{long_url}\n\n```python\n"
            + "\n".join(f"def fn_{k}(x): return x + {k}" for k in range(12))
            + "\n```\n"
        )
        journal = c.dir / "log" / "journal.jsonl"
        journal.parent.mkdir(parents=True, exist_ok=True)
        with journal.open("a", encoding="utf-8") as f:
            ts = 1700000000.0
            for i in range(25):
                f.write(json.dumps({"ts": ts + i * 3, "kind": "user", "text": f"压力测试问题 #{i}"}) + "\n")
                f.write(json.dumps({"ts": ts + i * 3 + 1, "kind": "assistant",
                                    "text": heavy_md.format(i=i)}) + "\n")
                f.write(json.dumps({"ts": ts + i * 3 + 2, "kind": "turn_end"}) + "\n")

        chrome_page.navigate(f"{server.address(httpd, hub)}#{c.dir.name}")
        chrome_page.wait_for("document.querySelectorAll('.say:not(.think)').length >= 25", timeout=15)

        # 1. Zero horizontal overflow across desktop, split-screen, and narrow viewports; narrow Settings scrolls.
        for w, h in ((1280, 860), (740, 700), (390, 844)):
            chrome_page.set_viewport(w, h)
            time.sleep(0.1)
            overflow = chrome_page.eval("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"horizontal page overflow {overflow}px at {w}x{h}"

        # Narrow Settings with every service listed must stay scrollable (not clipped to height: auto).
        chrome_page.set_viewport(680, 700)
        chrome_page.eval("void openSettings('account', 'pick')")
        chrome_page.wait_for("Boolean(document.querySelector('#dialog .service-tile[data-service=deepseek]'))")
        pane_box = chrome_page.eval("""(() => {
            const p = document.querySelector('#dialog .settings-page');
            return { client: p.clientHeight, scroll: p.scrollHeight };
        })()""")
        assert pane_box["client"] >= 150 and pane_box["scroll"] > pane_box["client"], pane_box
        chrome_page.eval("document.getElementById('dialog').close()")

        # 2. Scroll stickiness during live streaming: scrolled up must NOT yank to bottom, and #latest must appear.
        chrome_page.set_viewport(1280, 860)
        time.sleep(0.1)
        scroll_before = chrome_page.eval("""(() => {
            const l = document.getElementById('log');
            l.scrollTop = 120;
            l.dispatchEvent(new Event('scroll'));
            return l.scrollTop;
        })()""")
        assert scroll_before <= 150
        for k in range(5):
            c.emit({"type": "text", "delta": f"streaming-chunk-{k} "})
            time.sleep(0.03)
        chrome_page.wait_for("document.getElementById('log').textContent.includes('streaming-chunk-4')", timeout=10)
        time.sleep(0.15)
        after = chrome_page.eval("""(() => ({
            top: document.getElementById('log').scrollTop,
            latestHidden: document.getElementById('latest').hidden,
        }))()""")
        assert abs(after["top"] - scroll_before) < 40, f"streaming yanked scroll from {scroll_before} to {after['top']}"
        assert after["latestHidden"] is False, "#latest jump-to-bottom button stayed hidden while streaming below fold"

        # 3. Chinese IME safety: isComposing and Safari keyCode 229 must not submit input, pick popup, or save title.
        ime = chrome_page.eval("""(() => {
            const inp = document.getElementById('input');
            inp.value = 'nihao';
            inp.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true}));
            const ev229 = new KeyboardEvent('keydown', {key: 'Enter', bubbles: true});
            Object.defineProperty(ev229, 'keyCode', {get: () => 229});
            inp.dispatchEvent(ev229);
            const stillInput = inp.value;

            // With slash popup open, IME Enter must not accept a command.
            inp.value = '/he';
            inp.dispatchEvent(new Event('input'));
            const popupOpen = view.popupItems.length > 0;
            inp.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true}));
            const afterPopupIme = inp.value;
            hidePopup();

            // Inline title edit must ignore IME Enter.
            const t = document.getElementById('title');
            t.click();
            t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true}));
            const titleStillEditing = t.isContentEditable;
            t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
            return { stillInput, popupOpen, afterPopupIme, titleStillEditing };
        })()""")
        assert ime["stillInput"] == "nihao"
        assert ime["popupOpen"] is True and ime["afterPopupIme"] == "/he"
        assert ime["titleStillEditing"] is True

        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
        assert not chrome_page.console_errors, f"Console errors: {chrome_page.console_errors}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_web_e2e_a_command_stopped_by_the_person_reads_stopped_not_failed(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[call("bash", 1, command="sleep 30")]])
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.save_setting("api_base", srv.url)
        session.set_trust(tmp_path, True)
        address = server.address(httpd, hub)
        chrome_page.navigate(address)
        chrome_page.wait_for("Boolean(view.overview && view.overview.version)")
        chrome_page.eval("""(() => {
            const inp = document.getElementById('input');
            inp.value = 'wait a while';
            inp.dispatchEvent(new Event('input'));
            document.getElementById('composer').requestSubmit();
        })()""")
        chrome_page.wait_for("Boolean(document.querySelector('[data-kind=tool].running'))")
        time.sleep(1.2)
        chrome_page.eval("document.getElementById('send').click()")
        chrome_page.wait_for("view.state && !view.state.busy && document.body.textContent.includes('Stopped')")
        summary = "[...document.querySelectorAll('.turn > summary')].map(s => s.textContent).join('|')"
        live = chrome_page.wait_for(summary)
        assert "stopped" in live and "failed" not in live, live
        chrome_page.navigate(address.split("#")[0] + "#" + chrome_page.eval("location.hash.slice(1)"))
        chrome_page.wait_for("document.body.textContent.includes('Stopped')")
        again = chrome_page.wait_for(summary)
        assert "stopped" in again and "failed" not in again, again
        took = chrome_page.eval("document.querySelector('.turn > summary').textContent")
        assert took.startswith("Worked for 1s") or took.startswith("Worked for 2s"), took   # stopped, not 0s
        # the session's address pasted into a tab showing another page opens it there
        sid = chrome_page.eval("view.session")
        chrome_page.eval("document.getElementById('new').click()")
        chrome_page.wait_for("view.session === null && !location.hash")
        chrome_page.eval(f"location.hash = '{sid}'")
        chrome_page.wait_for(f"view.session === '{sid}' && document.body.textContent.includes('Stopped')")
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_the_page_an_error_names_can_be_opened(tmp_path, isolated_home, chrome_page):
    from test_failures import failing
    from test_runtime import serve
    api, url = serve(failing(402, {"error": {"message": "Add credits at https://example.com/credits."}}, []))
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        session.save_setting("api_base", url)
        session.set_trust(tmp_path, True)
        chrome_page.navigate(server.address(httpd, hub))
        chrome_page.wait_for("Boolean(view.overview && view.overview.version)")
        chrome_page.eval("""(() => {
            const inp = document.getElementById('input');
            inp.value = 'hi';
            inp.dispatchEvent(new Event('input'));
            document.getElementById('composer').requestSubmit();
        })()""")
        chrome_page.wait_for("Boolean(document.querySelector('.receipt.err'))")
        links = chrome_page.eval("[...document.querySelectorAll('.receipt.err a')].map(a => [a.href, a.target])")
        assert links == [["https://example.com/credits", "_blank"]]         # the full stop is not part of the link
        said = "(() => { const r = document.querySelector('.receipt.err').cloneNode(true); "
        said += "r.querySelector('.again')?.remove(); return r.textContent; })()"     # less its "Try again"
        assert chrome_page.eval(said).endswith("credits.")
    finally:
        httpd.shutdown()
        httpd.server_close()
        api.shutdown()
        api.server_close()


def _press(page, key, code):
    for kind in ("keyDown", "keyUp"):
        page.call("Input.dispatchKeyEvent", {"type": kind, "key": key, "code": key, "windowsVirtualKeyCode": code})


def _type(page, text):
    page.eval("document.getElementById('input').focus()")
    page.call("Input.insertText", {"text": text})


def _serve_page(tmp_path, srv, chrome_page):
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    session.save_setting("api_base", srv.url)
    session.set_trust(tmp_path, True)
    chrome_page.navigate(server.address(httpd, hub))
    chrome_page.wait_for("Boolean(view.overview && view.overview.version)")
    return httpd


def test_web_e2e_the_model_is_picked_on_a_new_session_without_starting_one(tmp_path, isolated_home, chrome_page):
    # Typed on the new-session page, then the model chip: no session is made (nor the folder asked about) until the
    # message is sent, what is typed stays, and the session the message starts gets what was picked.
    srv = FakeResponses([[say("low effort it is")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    hub = httpd.RequestHandlerClass.hub
    try:
        _type(chrome_page, "half a message")
        chrome_page.eval("document.getElementById('model').click()")
        chrome_page.wait_for("Boolean(document.querySelector('.pop button'))")
        assert chrome_page.eval("view.session") is None and not hub.controllers
        assert not chrome_page.eval("document.getElementById('dialog').open")
        assert chrome_page.eval("document.getElementById('input').value") == "half a message"
        chrome_page.eval("[...document.querySelectorAll('.pop button')]"
                         ".find(b => b.textContent.startsWith('Low')).click()")
        chrome_page.wait_for("document.querySelector('#model .effort').textContent === 'Low'")
        assert chrome_page.eval("view.session") is None and not hub.controllers
        assert chrome_page.eval("document.getElementById('input').value") == "half a message"
        assert chrome_page.eval("document.activeElement.id") == "input"          # typing goes on where it was
        chrome_page.eval("location.reload()")
        chrome_page.wait_for("typeof view !== 'undefined' && Boolean(view.overview)"
                             " && document.getElementById('input').value === 'half a message'")
        assert chrome_page.eval("view.session") is None
        assert chrome_page.eval("document.querySelector('#model .effort').textContent") == "Low"
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("view.state && !view.state.busy && document.body.innerText.includes('low effort it is')")
        assert chrome_page.eval("view.state.reasoning_effort") == "low"
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()
    assert srv.requests[0]["reasoning"]["effort"] == "low"


def test_web_e2e_up_and_down_go_through_sent_messages_and_back_to_the_draft(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[say("one")], [say("two")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    value = "document.getElementById('input').value"
    try:
        for text, n in (("first message", 1), ("second\nmessage", 2)):
            _type(chrome_page, text)
            _press(chrome_page, "Enter", 13)
            chrome_page.wait_for(f"view.state && !view.state.busy && !view.sending && view.sent.length === {n}")
        _type(chrome_page, "unfinished")
        _press(chrome_page, "ArrowUp", 38)                  # a draft is left only from its start: first the caret
        assert chrome_page.eval(value) == "unfinished" and chrome_page.eval("input.selectionStart") == 0
        _press(chrome_page, "ArrowUp", 38)
        assert chrome_page.eval(value) == "second\nmessage"
        _press(chrome_page, "ArrowUp", 38)                  # the caret is on its last line: it moves up a line
        assert chrome_page.eval(value) == "second\nmessage"
        _press(chrome_page, "ArrowUp", 38)
        assert chrome_page.eval(value) == "first message"
        _press(chrome_page, "ArrowUp", 38)                  # nothing older
        assert chrome_page.eval(value) == "first message"
        _press(chrome_page, "ArrowDown", 40)
        assert chrome_page.eval(value) == "second\nmessage"
        _press(chrome_page, "ArrowDown", 40)
        assert chrome_page.eval(value) == "unfinished"
        # another session: its own messages come first, then this browser's from elsewhere
        chrome_page.eval("document.getElementById('new').click()")
        chrome_page.wait_for(f"view.session === null && {value} === ''")
        _press(chrome_page, "ArrowUp", 38)
        assert chrome_page.eval(value) == "second\nmessage"
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_unsent_and_rewound_messages_come_back_without_replacing_the_input(tmp_path, isolated_home,
                                                                                  chrome_page):
    srv = FakeResponses([[call("bash", 1, command="sleep 30")], [say("done")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    value = "document.getElementById('input').value"
    try:
        _type(chrome_page, "wait a while")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("!view.sending && Boolean(document.querySelector('[data-kind=tool].running'))")
        _type(chrome_page, "and then this")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("document.body.textContent.includes('and then this')")
        _type(chrome_page, "typed meanwhile")
        _press(chrome_page, "Escape", 27)                   # stop, with text in the input
        chrome_page.wait_for("view.state && !view.state.busy && document.body.textContent.includes('back in the')")
        assert chrome_page.eval(value) == "and then this\n\ntyped meanwhile"
        assert "Not sent" in chrome_page.eval("document.body.textContent")
        chrome_page.eval("document.getElementById('input').value = ''")
        _type(chrome_page, "still typing")
        chrome_page.eval("[...document.querySelectorAll('.you .back')].pop().click()")
        chrome_page.wait_for("Boolean(document.querySelector('dialog[open]'))")
        chrome_page.wait_for("Boolean(dialog.querySelector('.rewind-confirm:not(:disabled)'))")
        chrome_page.eval("dialog.querySelector('[name=revert-files]').checked = false; "
                         "dialog.querySelector('.rewind-confirm').click()")
        chrome_page.wait_for(f"{value}.startsWith('wait a while')")
        assert chrome_page.eval(value) == "wait a while\n\nstill typing"
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_a_queued_message_is_taken_back_before_the_model_reads_it(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[call("bash", 1, command="sleep 6")], [say("done")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    try:
        _type(chrome_page, "wait a while")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("!view.sending && Boolean(document.querySelector('[data-kind=tool].running'))")
        _type(chrome_page, "oops, not this")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("Boolean(document.querySelector('.note.queued .link'))")
        chrome_page.eval("document.querySelector('.note.queued .link').click()")
        chrome_page.wait_for("document.getElementById('input').value === 'oops, not this'")
        chrome_page.wait_for("!document.querySelector('.note.queued')")
        chrome_page.wait_for("view.state && !view.state.busy", timeout=20)
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()
    assert len(srv.requests) == 2 and "oops, not this" not in json.dumps(srv.requests[1]["input"])


def test_web_e2e_typing_with_nothing_focused_writes_in_the_input(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    try:
        chrome_page.eval("document.activeElement.blur()")             # a click on the conversation, say
        for ch in "hi":
            chrome_page.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": ch, "text": ch})
            chrome_page.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": ch})
        assert chrome_page.eval("document.getElementById('input').value") == "hi"
        chrome_page.eval("document.getElementById('quick').focus()")  # a button clicked: letters still go in
        chrome_page.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "x", "text": "x"})
        assert chrome_page.eval("document.getElementById('input').value") == "hix"
        chrome_page.eval("document.getElementById('find').focus()")    # another field keeps its keys
        chrome_page.eval("search(true)")
        chrome_page.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "y", "text": "y"})
        assert chrome_page.eval("document.getElementById('input').value") == "hix"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_a_failed_turn_is_tried_again_with_the_same_message(tmp_path, isolated_home, chrome_page):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from fakes import send_json, send_sse, stream_events
    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(bodies) == 1:                                    # refused at once: not retried by the runtime
                send_json(self, 401, {"error": {"message": "bad key"}})
                return
            send_sse(self, stream_events({"id": "r", "status": "completed", "model": "fake", "output": [say("fine")],
                                          "usage": {"input_tokens": 1, "output_tokens": 1}}))

    fake = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=fake.serve_forever, daemon=True).start()

    class Srv:
        url = f"http://127.0.0.1:{fake.server_address[1]}"
    httpd = _serve_page(tmp_path, Srv, chrome_page)
    try:
        _type(chrome_page, "count the files")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("Boolean(document.querySelector('.receipt.err .again'))", timeout=20)
        _type(chrome_page, "a draft")
        chrome_page.eval("document.querySelector('.receipt.err .again').click()")
        chrome_page.wait_for("document.body.innerText.includes('fine')", timeout=20)
        assert chrome_page.eval("document.querySelectorAll('.you').length") == 1        # the message once, not twice
        assert not chrome_page.eval("Boolean(document.querySelector('.again'))")
        assert chrome_page.eval("document.getElementById('input').value") == "a draft"
    finally:
        httpd.shutdown()
        httpd.server_close()
        fake.shutdown()
        fake.server_close()
    assert len(bodies) == 2 and "count the files" in json.dumps(bodies[1]["input"])
    assert json.dumps(bodies[1]["input"]).count("count the files") == 1


def test_web_e2e_find_in_the_conversation_opens_folded_work_and_the_sidebar_searches_conversations(
        tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[call("bash", 1, command="echo needle-in-output")], [say("All done, nothing else.")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    try:
        _type(chrome_page, "find the haystack")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("view.state && !view.state.busy && document.body.innerText.includes('All done')",
                             timeout=20)
        # the turn is folded (the runs inside it stand open, for the one click that opens it)
        assert chrome_page.eval("[...document.querySelectorAll('#log > details')].every((d) => !d.open)")
        assert not chrome_page.eval("[...document.querySelectorAll('#log .step')].some((d) => d.checkVisibility())")
        chrome_page.eval("openFind()")                    # the desktop app's ⌘F
        chrome_page.call("Input.insertText", {"text": "NEEDLE-in"})
        # two: the command and its output
        chrome_page.wait_for("document.getElementById('findcount').textContent === '1 of 2'")
        assert chrome_page.eval("CSS.highlights.get('find-here').size") == 1
        assert chrome_page.eval("[...document.querySelectorAll('#log details')].some((d) => d.open)")
        _press(chrome_page, "Escape", 27)
        assert chrome_page.eval("document.getElementById('findbar').hidden && document.activeElement.id") == "input"
        chrome_page.eval("search(true)")                  # ⌘K: words of the reply, not of the name
        chrome_page.call("Input.insertText", {"text": "nothing else"})
        chrome_page.wait_for("Boolean(document.querySelector('#sessions .row.hit .line'))", timeout=10)
        assert "nothing else" in chrome_page.eval("document.querySelector('#sessions .row.hit .line').textContent")
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_the_composer_does_not_lose_or_misread_what_the_person_does(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[say("first")], [call("bash", 1, command="sleep 4")], [say("slept")],
                         [say("a path, read")]])
    project = tmp_path / "project"
    project.mkdir()                                  # snapshots must not include the test's Freehand home
    httpd = _serve_page(project, srv, chrome_page)
    value = "document.getElementById('input').value"
    busy = "Boolean(view.state && view.state.busy)"
    try:
        _type(chrome_page, "hello")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for(f"view.state && !{busy} && !view.sending && view.sent.length === 1 "
                             "&& document.getElementById('log').innerText.includes('first')")
        assert len(srv.requests) == 1
        # a double click on Send: the second click does not stop the turn the first one started
        _type(chrome_page, "sleep a while")
        chrome_page.eval("document.getElementById('send').click()")
        chrome_page.wait_for(busy)
        chrome_page.eval("document.getElementById('send').dispatchEvent(new MouseEvent('click', {detail: 2}))")
        assert chrome_page.eval(busy) and not chrome_page.eval("view.state.stopping")
        # Esc that ends an IME composition stops nothing
        chrome_page.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', isComposing: true}))")
        assert chrome_page.eval(busy) and not chrome_page.eval("view.state.stopping")
        chrome_page.wait_for(f"!{busy} && !view.sending && document.getElementById('log').innerText.includes('slept')",
                             timeout=20)
        assert len(srv.requests) == 3
        # an unknown command stays in the input; a path is a message
        _type(chrome_page, "/modle gpt")
        _press(chrome_page, "Enter", 13)
        assert chrome_page.eval(value) == "/modle gpt" and "/model?" in chrome_page.eval("$('notice').textContent")
        chrome_page.eval("document.getElementById('input').value = ''")
        _type(chrome_page, "/usr/local/bin is not on my PATH")
        _press(chrome_page, "Enter", 13)
        # A streamed word can appear before the turn ends; starting the shell then would share into that turn.
        chrome_page.wait_for(f"!{busy} && !view.sending && document.body.innerText.includes('a path, read')",
                             timeout=20)
        assert len(srv.requests) == 4
        # the person's own command: shown running, and Esc stops it
        _type(chrome_page, "!sleep 30")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for("Boolean(view.shelling) && $('notice').textContent.includes('Esc stops it')")
        t0 = time.time()
        _press(chrome_page, "Escape", 27)
        chrome_page.wait_for("!view.shelling && document.body.innerText.includes('[stopped]')", timeout=10)
        assert time.time() - t0 < 8
        # scrolled up by a little while text arrives: left where it was
        chrome_page.eval("for (let i = 0; i < 60; i++) add(el('p', '', 'filler ' + i)); toBottom()")
        chrome_page.eval("log.scrollTop -= 60; followScroll()")
        top = chrome_page.eval("log.scrollTop")
        chrome_page.eval("add(el('p', '', 'more'))")
        assert chrome_page.eval("log.scrollTop") == top and not chrome_page.eval("$('latest').hidden")
        # another tab's draft is not written over by this one's
        chrome_page.eval("localStorage.setItem('freehand.drafts', JSON.stringify({other: 'from the other tab'}))")
        _type(chrome_page, "mine")
        chrome_page.eval("saveDrafts()")
        kept = chrome_page.eval("JSON.parse(localStorage.getItem('freehand.drafts'))")
        assert kept["other"] == "from the other tab" and "mine" in kept.values()
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()
    assert len(srv.requests) == 4 and "/usr/local/bin is not on my PATH" in json.dumps(srv.requests[3]["input"])


def test_web_e2e_two_tabs_on_one_session_stay_in_step(tmp_path, isolated_home, chrome_page):
    srv = FakeResponses([[say("first")], [call("bash", 1, command="sleep 3")], [say("slept")]])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    hub = httpd.RequestHandlerClass.hub
    busy = "Boolean(view.state && view.state.busy)"
    try:
        _type(chrome_page, "hello")
        _press(chrome_page, "Enter", 13)
        chrome_page.wait_for(f"view.state && !{busy} && view.sent.length === 1")
        sid = chrome_page.eval("view.session")
        c = hub.controller(sid)
        c.send("sleep a while")                             # from the other tab (the API, as it would)
        chrome_page.wait_for(busy)                           # this tab shows the model working: Esc can stop it
        chrome_page.eval("openFind()")                       # Esc closes what is open, before it stops anything
        _press(chrome_page, "Escape", 27)
        assert chrome_page.eval(busy) and not chrome_page.eval("view.state.stopping")
        chrome_page.wait_for(f"!{busy}", timeout=20)
        hub.controller(sid)
        session.set_title(c.dir, "renamed elsewhere")
        c.emit({"type": "title", "title": "renamed elsewhere"})
        chrome_page.wait_for("document.getElementById('title').textContent === 'renamed elsewhere'")
        hub.remove(sid)                                       # deleted in the other tab
        chrome_page.wait_for("view.session === null && document.body.innerText.includes('was deleted')")
        chrome_page.eval("history.back()")                   # Back: the session it was, now gone, said so
        chrome_page.wait_for("$('notice').textContent.includes('not here')", timeout=10)
        assert not chrome_page.exceptions, f"JS exceptions: {chrome_page.exceptions}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_the_opening_animation_is_on_the_chosen_theme(tmp_path, isolated_home, chrome_page):
    # A dark theme chosen in Settings, on a light system: the animation is on the page's dark background, the name in
    # the light ink of the logo for a dark page, from its first frame.
    srv = FakeResponses([])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    try:
        session.save_setting("web_theme", "dark")
        chrome_page.call("Emulation.setEmulatedMedia", {"features": [
            {"name": "prefers-color-scheme", "value": "light"},
            {"name": "prefers-reduced-motion", "value": "no-preference"}]})
        chrome_page.call("Page.addScriptToEvaluateOnNewDocument", {
            "source": "Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false})"})
        chrome_page.eval("sessionStorage.clear(); location.reload()")
        chrome_page.wait_for("Boolean(document.querySelector('#splash svg .word path'))")
        assert chrome_page.eval("document.documentElement.dataset.theme") == "dark"
        splash = "getComputedStyle(document.getElementById('splash')).backgroundColor"
        assert chrome_page.eval(splash) == "rgb(15, 15, 17)"
        word = "document.querySelector('#splash .word path').getAttribute('fill')"
        assert chrome_page.eval(word) == "rgb(245,245,242)"
        chrome_page.wait_for("!document.getElementById('splash')", timeout=10)
        # A page that came without the theme on it (an older service, a page kept from before): the theme the app then
        # puts on turns the name to its ink with the background, never dark ink on a dark background.
        session.save_setting("web_theme", "system")
        chrome_page.eval("sessionStorage.clear(); location.reload()")
        chrome_page.wait_for("Boolean(document.querySelector('#splash svg .word path'))")
        chrome_page.wait_for(f"typeof view !== 'undefined' && view.overview && {word} === 'rgb(11,11,12)'")
        chrome_page.eval("applyTheme('dark')")                 # as the settings, read once the page is up, say
        chrome_page.wait_for(f"{word} === 'rgb(245,245,242)'")
        assert chrome_page.eval(splash) == "rgb(15, 15, 17)"
        chrome_page.wait_for("!document.getElementById('splash')", timeout=10)
        assert not chrome_page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_e2e_the_opening_animation_ends_as_the_sidebar_logo_and_plays_once_per_tab(
        tmp_path, isolated_home, chrome_page):
    # Under automation the page opens straight away; a person sees the logo written once, landing on the sidebar's.
    srv = FakeResponses([])
    httpd = _serve_page(tmp_path, srv, chrome_page)
    try:
        assert chrome_page.eval("navigator.webdriver && !document.getElementById('splash')")
        chrome_page.call("Page.addScriptToEvaluateOnNewDocument", {
            "source": "Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false})"})
        chrome_page.eval("sessionStorage.clear(); location.reload()")
        chrome_page.wait_for("Boolean(document.querySelector('#splash svg .mark path'))")
        assert chrome_page.eval("document.documentElement.classList.contains('splashing') && "
                                "getComputedStyle(document.querySelector('#side .logo')).visibility === 'hidden'")
        # half way through it is being written: the mark is a growing stroke, not the finished outline
        chrome_page.wait_for("(() => { const p = document.querySelector('#splash .mark path'); "
                             "return p && p.getAttribute('d').includes('A'); })()", timeout=5)
        # the flight: at its last frame the logo lies exactly over the sidebar's, which then takes its place
        chrome_page.eval("""(() => {
          const overlay = document.getElementById('splash'), remove = overlay.remove.bind(overlay);
          overlay.remove = () => {
            const img = [...document.querySelectorAll('#side .logo img')].find(i => i.offsetWidth);
            const a = overlay.querySelector('svg').getBoundingClientRect(), b = img.getBoundingClientRect();
            window.landed = [a.left - b.left, a.top - b.top, a.width - b.width, a.height - b.height];
            remove();
          };
        })()""")
        chrome_page.wait_for("!document.getElementById('splash')", timeout=8)
        assert all(abs(d) < 0.5 for d in chrome_page.eval("window.landed"))
        assert chrome_page.eval("!document.documentElement.classList.contains('splashing') && "
                                "getComputedStyle(document.querySelector('#side .logo')).visibility === 'visible'")
        chrome_page.eval("location.reload()")
        chrome_page.wait_for("document.readyState === 'complete' && Boolean(document.getElementById('app'))")
        assert chrome_page.eval("!document.getElementById('splash')")
        assert not chrome_page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()
