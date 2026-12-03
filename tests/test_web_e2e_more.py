"""The browser interface in a real headless Chromium, beyond a turn: another process's turn followed, sessions that
finish in the background, the drawer beside the input, settings that ask first, a reply stopped midway, images sent
again, messages edited in place, text files attached, the sidebar complete, pins and archives, keys. Offline: the
model APIs are scripted (fakes.py), and Chromium is driven over the DevTools protocol (test_web_e2e.CDPPage)."""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import test_web_e2e as e2e
from fakes import FakeResponses, call, say, send_json, send_sse, stream_events
from freehand import server, session
from freehand.runtime.agent import Agent

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5E"
                       "rkJggg==")
_type, _press = e2e._type, e2e._press


@pytest.fixture()
def page(chrome_binary):
    p = e2e.CDPPage(chrome_binary)
    try:
        yield p
    finally:
        p.close()


def serve(tmp_path, url, page, before=None):
    """The page of a server on *tmp_path*, its model at *url*; *before*: a script run in the page before its own."""
    httpd, hub = server.make_server(tmp_path, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    session.save_setting("api_base", url)
    session.set_trust(tmp_path, True)
    if before:
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": before})
    page.navigate(server.address(httpd, hub))
    page.wait_for("typeof view !== 'undefined' && Boolean(view.overview)"
                  " && Boolean(document.querySelector('#log .welcome'))"
                  " && [...document.querySelectorAll('#log .welcome img')].filter(i => i.checkVisibility())"
                  ".every(i => i.complete && i.naturalHeight > 0)")
    return httpd, hub


def stop(httpd, *fakes):
    httpd.shutdown()
    httpd.server_close()
    for f in fakes:
        f.close()


def send(page, text):
    _type(page, text)
    _press(page, "Enter", 13)


def key(page, k, code, vk, modifiers=0):
    for kind in ("keyDown", "keyUp"):
        page.call("Input.dispatchKeyEvent", {"type": kind, "key": k, "code": code, "windowsVirtualKeyCode": vk,
                                             "modifiers": modifiers})


IDLE = "view.state && !view.state.busy && !view.state.elsewhere"


def test_a_turn_run_by_another_process_is_followed_and_what_is_sent_meanwhile_stays(tmp_path, isolated_home, page):
    def slow(body):
        time.sleep(2.5)
        return [say("answered in the terminal")]
    srv = FakeResponses([[say("first")], slow])
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        send(page, "hello")
        page.wait_for(f"{IDLE} && view.sent.length === 1")
        other = Agent(session.sessions_dir() / page.eval("view.session"))       # the terminal, on this session
        other.log_to_stderr = False
        other.start()
        threading.Thread(target=other.submit, args=("asked in the terminal",), daemon=True).start()
        page.wait_for("view.state.elsewhere && document.body.innerText.includes('asked in the terminal')")
        assert page.eval("document.getElementById('composer').classList.contains('busy')")
        assert page.eval("Boolean(document.querySelector('.turn.live'))")              # Working, with its time
        assert page.eval("document.title").startswith("● ")
        assert "another Freehand window or terminal" in page.eval("$('hint').textContent")
        send(page, "me too")
        page.wait_for("$('notice').textContent.includes('another Freehand window or terminal')")
        assert page.eval("document.getElementById('input').value") == "me too"          # kept, not dropped
        page.wait_for(f"{IDLE} && document.body.innerText.includes('answered in the terminal')", timeout=20)
        page.wait_for("$('notice').hidden")                     # "send it once that turn is done": it is
        assert not page.eval("Boolean(document.querySelector('.turn.live'))")
        assert not page.eval("document.title").startswith("● ")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


NOTIFY = """window.__notes = [];
window.Notification = class { constructor(title, o) { this.title = title; this.body = o.body; __notes.push(this); }
  close() {} static get permission() { return "granted"; } static requestPermission() { return "granted"; } };"""


def test_a_session_that_finishes_in_the_background_notifies_and_its_notification_opens_it(tmp_path, isolated_home,
                                                                                          page):
    def slow(body):
        time.sleep(2)
        return [say("done in the background")]
    srv = FakeResponses([slow])
    session.save_setting("notify", "system")
    httpd, hub = serve(tmp_path, srv.url, page, before=NOTIFY)
    try:
        c = hub.create(tmp_path)
        c.send("work on it")
        page.eval("document.hasFocus = () => false")             # the person is in another window
        page.eval("loadOverview()")
        page.wait_for(f"view.busyIds.has({c.dir.name!r}) && document.title.startsWith('● ')")
        while hub.busy():
            time.sleep(0.1)
        page.eval("loadOverview()")
        page.wait_for("__notes.length === 1")
        assert page.eval("[__notes[0].title, __notes[0].body]") == ["work on it", "The model is done."]
        assert page.eval("document.title").startswith("✓ ")                 # finished, not seen yet
        page.eval("__notes[0].onclick()")
        page.wait_for(f"view.session === {c.dir.name!r} && document.body.innerText.includes('done in the background')")
        page.wait_for("!document.title.startsWith('✓ ')")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


# The desktop app: an unsigned build's page has its permission denied (macOS refuses the app), so the page leaves
# notifications to the app's own process, which shows its own card (desktop/notice.js).
DESKTOP_NOTIFY = """window.__notes = []; window.__desk = [];
window.Notification = class { constructor(title, o) { __notes.push(title); } close() {}
  static get permission() { return "denied"; } static requestPermission() { return "denied"; } };
window.freehandDesktop = { platform: 'darwin', attention() {}, focus() {},
  notify: (title, body, id, look) => __desk.push([title, body, id, look]),
  onCommand: (fn) => { window.__command = fn; } };"""


def test_in_the_desktop_app_a_finished_session_notifies_through_the_app(tmp_path, isolated_home, page):
    def slow(body):
        time.sleep(2)
        return [say("done in the background")]
    srv = FakeResponses([slow])
    httpd, hub = serve(tmp_path, srv.url, page, before=DESKTOP_NOTIFY)
    pane = "document.querySelector('#dialog .pane')"
    try:
        page.eval("void openSettings('defaults')")
        page.wait_for(f"Boolean({pane}) && {pane}.textContent.includes('Notifications')")
        page.eval("document.querySelector('#dialog .switch[aria-label=\"Notify when a reply is ready\"]').click()")
        deadline = time.time() + 10
        while session.load_settings().get("notify") != "system" and time.time() < deadline:
            time.sleep(0.05)
        assert session.load_settings().get("notify") == "system"     # on, though the page's permission is denied
        assert "Notifications are blocked" not in page.eval(f"{pane}.textContent")
        page.eval("document.getElementById('dialog').close()")
        page.wait_for("view.notify === 'system'")

        c = hub.create(tmp_path)
        c.send("work on it")
        page.eval("document.hasFocus = () => false")
        page.eval("loadOverview()")
        page.wait_for(f"view.busyIds.has({c.dir.name!r})")
        while hub.busy():
            time.sleep(0.1)
        page.eval("loadOverview()")
        page.wait_for("__desk.length === 1")
        assert page.eval("__desk[0].slice(0, 3)") == ["work on it", "The model is done.", c.dir.name]
        dark = page.eval("getComputedStyle(document.documentElement).colorScheme === 'dark'")
        assert page.eval("__desk[0][3]") == {"ok": True, "dark": dark, "lang": "en"}    # the card's look
        assert page.eval("__notes.length") == 0                  # not the page's own, which the app would lose
        page.eval(f"__command('session', {c.dir.name!r})")       # its notification was clicked
        page.wait_for(f"view.session === {c.dir.name!r} && document.body.innerText.includes('done in the background')")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_the_drawer_leaves_the_input_in_sight_and_closes_from_beside_it(tmp_path, isolated_home, page):
    srv = FakeResponses([[call("bash", 1, command="echo hi > made.txt")], [say("made it")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    clear = """(() => { const d = $('drawer').getBoundingClientRect();
        return ['send', 'model', 'composer'].every((id) => $(id).getBoundingClientRect().right <= d.left + 0.5); })()"""
    try:
        send(page, "make a file")
        page.wait_for(f"{IDLE} && document.body.innerText.includes('made it')")
        for width in (1600, 1320, 1000, 800):
            page.set_viewport(width, 800)
            page.eval("showChanges()")
            page.wait_for("!$('drawer').hidden && view.drawer === 'changes'")
            assert page.eval(clear), f"the drawer covers the input at {width}px"
            assert page.eval("$('side').getBoundingClientRect().right <= 0") == (width <= 1320)
            assert page.eval("document.documentElement.scrollWidth - innerWidth") <= 1
        page.eval("$('menu').click()")                        # the sidebar, over the page beside the drawer
        page.wait_for("$('app').classList.contains('nav') && getComputedStyle($('scrim')).display === 'block'")
        page.eval("$('scrim').click()")
        assert not page.eval("$('app').classList.contains('nav')") and not page.eval("$('drawer').hidden")
        page.set_viewport(700, 800)                           # a phone: the drawer over the page, a tap beside it
        page.wait_for("getComputedStyle($('scrim')).display === 'block'")
        page.eval("document.elementFromPoint(20, 400).click()")
        page.wait_for("$('drawer').hidden && view.drawer === null")
        page.set_viewport(390, 800)                           # and the sidebar likewise
        page.eval("$('menu').click()")
        page.wait_for("$('app').classList.contains('nav')")
        page.eval("document.elementFromPoint(370, 400).click()")
        page.wait_for("!$('app').classList.contains('nav')")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_overview_changes_follow_a_running_turn_and_an_undo(tmp_path, isolated_home, page):
    release_reply = threading.Event()

    def finish(_body):
        release_reply.wait(20)
        return [say("made one")]

    srv = FakeResponses([[call("bash", 1, command="echo 1 > a1 && echo 2 > a2")], [say("made two")],
                         [call("bash", 2, command="echo 3 > b1")], finish])
    work = tmp_path / "work"                              # not the home the fixture made beside it
    work.mkdir()
    httpd, hub = serve(work, srv.url, page)
    count = "document.querySelector('.overview-changes .overview-hint')?.textContent"
    title = "document.querySelector('.overview-changes').title"
    try:
        send(page, "first message")
        page.wait_for(f"{IDLE} && view.changes?.files.length === 2")
        page.eval("document.querySelector('.workspace-menu').click()")
        page.wait_for(f"{count} === '2 files'")
        assert "since “first message”" in page.eval(title)
        page.eval("closeMenus()")
        send(page, "second message")
        page.wait_for("view.state.busy")
        page.eval("document.querySelector('.workspace-menu').click()")
        page.wait_for(f"view.state.busy && {count} === '1 file'", timeout=10)
        assert "since “second message”" in page.eval(title)       # updates while the menu and turn stay open
        release_reply.set()
        page.wait_for(f"{IDLE} && document.body.innerText.includes('made one')", timeout=20)
        page.eval("document.querySelector('.overview-changes').click()")
        page.wait_for("$('drawer-title').textContent === 'Changes since “second message”'")
        page.eval("[...document.querySelectorAll('#drawer-body button')].find(b => b.textContent === 'Undo these')"
                  ".click()")
        page.wait_for("document.getElementById('dialog').open")
        page.eval("[...document.querySelectorAll('#dialog button')].find(b => b.textContent.startsWith('Yes')).click()")
        # what an undo would now put back: the first message's changes, said to be since it
        page.wait_for("view.changes?.files.length === 2 && view.changes.label === 'first message'")
        page.eval("document.querySelector('.workspace-menu').click()")
        page.wait_for(f"{count} === '2 files' && {title}.includes('since “first message”')")
        page.wait_for("$('drawer-title').textContent === 'Changes since “first message”'")
        assert not (work / "b1").exists() and (work / "a1").exists()
        assert not page.exceptions, page.exceptions
    finally:
        release_reply.set()
        stop(httpd, srv)


def test_settings_ask_before_removing_or_replacing_and_say_what_they_did(tmp_path, isolated_home, page):
    srv = FakeResponses([])
    httpd, hub = serve(tmp_path, srv.url, page)
    pane = "document.querySelector('#dialog .pane')"
    click = "[...document.querySelectorAll('#dialog button')].find(b => b.textContent === %s).click()"
    try:
        # a connection: added with its key, then deleted only once that is confirmed
        anywhere = "[...document.querySelectorAll('dialog[open] button')].find(b => b.textContent === %s).click()"
        key = "document.querySelector('#dialog input[aria-label=\"API key\"]')"
        page.eval("void openSettings('account', 'deepseek')")
        page.wait_for(f"Boolean({key})")
        page.eval(f"{key}.value = 'sk-test'; "      # kept off the default, which cannot be deleted
                  "document.querySelector('#dialog [aria-label=\"Use for new conversations\"]').click()")
        page.eval(click % "'Add connection'")
        page.wait_for("$('toasts').textContent.includes('Connection added')")
        page.wait_for(f"{pane}.textContent.includes('Delete connection')")
        page.eval(click % "'Delete connection'")
        page.wait_for("document.body.textContent.includes('Delete connection?')")
        page.eval(anywhere % "'Cancel'")
        page.wait_for("!document.body.textContent.includes('Delete connection?')")
        assert page.eval(f"{pane}.textContent.includes('DeepSeek')")
        page.eval(click % "'Delete connection'")
        page.wait_for("document.body.textContent.includes('Delete connection?')")
        page.eval("[...document.querySelectorAll('dialog[open] button.danger')].pop().click()")
        page.wait_for(f"!{pane}.textContent.includes('DeepSeek')")

        page.eval("[...document.querySelectorAll('#dialog nav button')].find(b => b.dataset.tab === 'mcp').click()")
        fill = ("(() => { const f = [...document.querySelectorAll('#dialog .pane form input')];"
                " const set = (n, v) => { f[n].value = v; f[n].dispatchEvent(new Event('input')); };"
                " set(0, 'files'); set(1, %s); document.querySelector('#dialog .pane form').requestSubmit(); })()")
        page.eval(fill % "'echo one'")
        page.wait_for("$('toasts').textContent.includes('Files added')")
        page.eval(fill % "'echo two'")
        page.wait_for(f"{pane}.textContent.includes('There is a server named files already. Replace it?')")
        page.eval(click % "'Replace'")
        page.wait_for(f"{pane}.textContent.includes('echo two')")
        assert session.load_settings()["mcp_servers"]["files"]["command"] == "echo"
        assert session.load_settings()["mcp_servers"]["files"]["args"] == ["two"]
        page.eval(click % "'Remove'")
        page.wait_for(f"{pane}.textContent.includes('Remove files?')")
        page.eval(click % "'Remove'")
        page.wait_for(f"{pane}.textContent.includes('No MCP servers yet.')")
        page.eval("document.getElementById('dialog').close()")

        base = server.address(httpd, hub).split("/?")[0]
        page.call("Browser.setPermission", {"permission": {"name": "notifications"}, "setting": "denied",
                                            "origin": base})
        page.eval("void openSettings('defaults')")
        page.wait_for(f"Boolean({pane}) && {pane}.textContent.includes('Notifications')")
        page.eval("document.querySelector('#dialog .switch[aria-label=\"Notify when a reply is ready\"]').click()")
        page.wait_for(f"{pane}.textContent.includes('Notifications are blocked for this page')")
        assert session.load_settings().get("notify") is None
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


class Stalls:
    """Streams the start of a reply, then waits (until closed); every later request is answered at once."""

    def __init__(self):
        self.requests, self.stop = [], threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if len(outer.requests) > 1:
                    send_sse(self, stream_events({"id": "r", "status": "completed", "model": "fake",
                                                  "output": [say("going on")], "usage": {}}))
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta in ("Half of ", "a reply"):
                    ev = {"type": "response.output_text.delta", "output_index": 0, "delta": delta}
                    self.wfile.write(f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode())
                self.wfile.flush()
                outer.stop.wait(30)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()


def test_a_reply_stopped_midway_stays_and_the_model_goes_on_from_it(tmp_path, isolated_home, page):
    srv = Stalls()
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        send(page, "tell me")
        page.wait_for("document.body.innerText.includes('Half of a reply')")
        _press(page, "Escape", 27)
        page.wait_for(f"{IDLE} && document.body.innerText.includes('the model has what it wrote so far')")
        page.eval("window.__beforeReload = 1; location.reload()")
        page.wait_for("!window.__beforeReload && (typeof view !== 'undefined' && view.state) "
                      "&& Boolean(document.querySelector('.say.cut'))")
        assert page.eval("document.querySelector('.say.cut').dataset.raw") == "Half of a reply"
        send(page, "go on")
        page.wait_for("document.body.innerText.includes('going on')")
    finally:
        stop(httpd, srv)
    assert "Half of a reply" in json.dumps(srv.requests[1]["input"])


def test_try_again_sends_the_images_of_the_message_again(tmp_path, isolated_home, page):
    bodies = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            bodies.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if len(bodies) == 1:
                send_json(self, 401, {"error": {"message": "bad key"}})
                return
            send_sse(self, stream_events({"id": "r", "status": "completed", "model": "fake",
                                          "output": [say(f"answer {len(bodies)}")], "usage": {}}))
    fake = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=fake.serve_forever, daemon=True).start()
    project = tmp_path / "project"
    project.mkdir()                                  # rewind snapshots must not capture the test's own state
    httpd, hub = serve(project, f"http://127.0.0.1:{fake.server_address[1]}", page)
    try:
        page.eval(f"view.images.push({{name: 'dot.png', data: {base64.b64encode(PNG).decode()!r}, "
                  "url: 'data:image/png;base64,' + " + repr(base64.b64encode(PNG).decode()) + "}); drawThumbs()")
        send(page, "what is in it")
        page.wait_for("Boolean(document.querySelector('.receipt.err .again'))", timeout=20)
        page.eval("document.querySelector('.receipt.err .again').click()")
        page.wait_for(f"{IDLE} && document.body.innerText.includes('answer 2')", timeout=20)
        assert page.eval("document.querySelectorAll('.you').length") == 1
        assert page.eval("document.querySelectorAll('.you .pics img').length") == 1
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd)
        fake.shutdown()
        fake.server_close()
    assert len(bodies) == 2 and all('"input_image"' in json.dumps(b["input"]) for b in bodies)


def test_text_files_go_with_a_message_and_other_files_are_refused_or_given_as_paths(tmp_path, isolated_home, page):
    srv = FakeResponses([[say("read it")]])
    notes = tmp_path / "notes.py"
    notes.write_text("print('```')\n")
    pdf = tmp_path / "paper.pdf"
    pdf.write_bytes(b"%PDF-1.4 binary")
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        doc = page.call("DOM.getDocument")["root"]["nodeId"]
        node = page.call("DOM.querySelector", {"nodeId": doc, "selector": "#file"})["nodeId"]
        page.call("DOM.setFileInputFiles", {"nodeId": node, "files": [str(notes), str(pdf)]})
        page.wait_for("document.querySelectorAll('#thumbs .file').length === 2")
        page.wait_for("$('toasts').textContent.includes('only images and text files')")
        send(page, "look at this")
        page.wait_for("$('notice').textContent.includes('Remove or reattach')")
        assert not srv.requests
        assert page.eval("input.value") == "look at this"
        page.eval("$('thumbs').querySelector('.bad button').click(); send()")
        page.wait_for("document.body.innerText.includes('read it')")
    finally:
        stop(httpd, srv)
    sent = srv.requests[0]["input"][0]["content"][0]["text"]
    assert sent.endswith("look at this\n\nnotes.py:\n````py\nprint('```')\n````")   # a fence longer than its own


def test_older_desktop_bridges_show_file_cards_without_native_previews(tmp_path, isolated_home, page):
    srv = FakeResponses([])
    stub = "window.freehandDesktop = { platform: 'linux', pathFor: (f) => '/data/' + f.name };"
    httpd, hub = serve(tmp_path, srv.url, page, before=stub)
    try:
        page.eval("attach([new File(['%PDF'], 'my paper.pdf', {type: 'application/pdf'})])")
        assert page.eval("$('input').value") == ''
        assert page.eval("view.files[0].path") == '/data/my paper.pdf'
        assert page.eval("document.querySelector('.file-card-name').textContent") == 'my paper.pdf'
        page.eval("attach([new File(['x = 1'], 'a.py', {type: 'text/x-python'})], true)")     # Shift: paths
        assert page.eval("$('input').value") == '/data/a.py '
    finally:
        stop(httpd, srv)


def _listed(d, title, asked):
    session.set_title(d, title)
    (d / "messages.json").write_text(json.dumps([{"items": 0, "commit": None, "text": title, "time": asked}]))


def test_the_sidebar_lists_every_project_and_session_and_search_finds_projects(tmp_path, isolated_home, page):
    srv = FakeResponses([])
    here = (tmp_path / "here").resolve()
    here.mkdir()
    for i in range(server.MAX_LISTED + 2):
        folder = (tmp_path / f"proj-{i:02d}").resolve()
        folder.mkdir()
        _listed(session.create(folder, interactive=True), f"in {i}", 2000.0 + i)
    crowded = (tmp_path / "proj-00").resolve()
    for i in range(server.MAX_LISTED):
        _listed(session.create(crowded, interactive=True), f"more {i}", 500.0 + i)
    httpd, hub = serve(here, srv.url, page)
    try:
        page.set_viewport(1280, 900)
        assert page.eval("document.querySelector('#conversations h2').textContent") == "Conversations"
        assert page.eval("document.querySelectorAll('#sessions .proj').length") == server.MAX_LISTED
        page.eval("[...document.querySelectorAll('#sessions .all.projects')][0].click()")
        page.wait_for(f"document.querySelectorAll('#sessions .proj').length === {server.MAX_LISTED + 3}")
        box = "[...document.querySelectorAll('#sessions .proj')].find(p => p.querySelector('.proj-head').title"
        box += ".endsWith('proj-00'))"
        page.eval(f"{box}.querySelector('.all').click()")
        page.wait_for(f"{box}.querySelectorAll('.row').length === {server.MAX_LISTED + 1}")
        page.eval("search(true)")
        page.call("Input.insertText", {"text": "proj-01"})
        page.wait_for("Boolean(document.querySelector('#sessions .row.project'))")
        page.eval("document.querySelector('#sessions .row.project').click()")
        page.wait_for("view.cwd.endsWith('proj-01') && $('find').parentNode.hidden")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_sessions_are_pinned_and_archived_from_their_menu(tmp_path, isolated_home, page):
    srv = FakeResponses([])
    here = tmp_path.resolve()
    ids = []
    for i in range(3):
        d = session.create(here, interactive=True)
        _listed(d, f"talk {i}", 1000.0 + i)
        ids.append(d.name)
    httpd, hub = serve(tmp_path, srv.url, page)
    rows = "[...document.querySelectorAll('#sessions .proj .row')].map(r => r.querySelector('.name').textContent)"
    pick = "[...document.querySelectorAll('.pop button')].find(b => b.textContent === %r).click()"
    menu = "document.querySelector('[data-menu=\"session:%s\"]').click()"
    try:
        assert page.eval(rows) == ["talk 2", "talk 1", "talk 0"]
        page.eval(menu % ids[0])
        page.eval(pick % "Pin to the top")
        page.wait_for(f"JSON.stringify({rows}) === JSON.stringify(['talk 0', 'talk 2', 'talk 1'])")
        assert page.eval("Boolean(document.querySelector('#sessions .row.pinned svg'))")
        page.eval(menu % ids[1])
        page.eval(pick % "Archive")
        page.wait_for(f"JSON.stringify({rows}) === JSON.stringify(['talk 0', 'talk 2'])")
        page.eval("search(true)")
        page.call("Input.insertText", {"text": "talk 1"})
        page.wait_for("[...document.querySelectorAll('#sessions .row .meta')].some(m => m.textContent.startsWith("
                      "'archived'))")
        page.eval("document.querySelector('#sessions .row').click()")
        page.wait_for(f"view.session === {ids[1]!r} && $('title').classList.contains('archived')")
        page.eval("$('more').click()")
        page.eval(pick % "Unarchive")
        page.wait_for("!$('title').classList.contains('archived')")
        page.eval("search(false)")
        page.wait_for(f"{rows}.length === 3")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_slash_commands_that_are_messages_are_offered_and_sent_as_their_text(tmp_path, isolated_home, page):
    srv = FakeResponses([[say("hello sent")]])
    mine = isolated_home / "commands"
    mine.mkdir(parents=True)
    (mine / "hello.md").write_text("---\ndescription: say hello\n---\nSay hello to $ARGUMENTS.\n")
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        page.wait_for("view.commands.some(c => c.name === 'hello')")
        _type(page, "/hell")
        page.wait_for("[...document.querySelectorAll('#popup .k')].some(k => k.textContent === '/hello')")
        assert page.eval("$('popup').getAttribute('role')") == "listbox"
        _press(page, "Enter", 13)
        assert page.eval("$('input').value") == "/hello "
        _type(page, "the world")
        _press(page, "Enter", 13)
        page.wait_for("document.body.innerText.includes('hello sent')")
        page.eval("help()")                                   # the list of keys names it too
        assert "/hello" in page.eval("document.getElementById('dialog').textContent")
    finally:
        stop(httpd, srv)
    assert "Say hello to the world." in json.dumps(srv.requests[0]["input"])


def test_keys_toggle_the_sidebar_list_the_keys_rename_and_return_from_menus(tmp_path, isolated_home, page):
    srv = FakeResponses([[say("hi")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    meta = 4                                                  # ⌘; the page takes Ctrl alike
    try:
        page.set_viewport(1400, 860)
        send(page, "a session")
        page.wait_for(f"{IDLE} && document.body.innerText.includes('hi')")
        assert page.eval("$('model').title").endswith(f"Using {srv.url}")           # not "Not signed in"
        key(page, "b", "KeyB", 66, meta)
        page.wait_for("$('app').classList.contains('noside') && getComputedStyle($('side')).display === 'none'")
        assert page.eval("$('menu').offsetParent !== null")
        page.eval("window.__beforeReload = 1; location.reload()")
        page.wait_for("!window.__beforeReload && (typeof view !== 'undefined' && view.state)")
        assert page.eval("$('app').classList.contains('noside')")                       # kept
        page.eval("$('menu').click()")
        page.wait_for("!$('app').classList.contains('noside') && $('side').getBoundingClientRect().width > 200")
        key(page, "/", "Slash", 191, meta)
        page.wait_for("$('dialog').open && $('dialog').textContent.includes('Keys and commands')")
        page.eval("$('dialog').close()")
        key(page, "F2", "F2", 113)
        page.wait_for("$('title').isContentEditable && document.activeElement.id === 'title'")
        _press(page, "Escape", 27)
        page.wait_for("!$('title').isContentEditable")
        page.eval("$('title').focus()")
        _press(page, "Enter", 13)
        page.wait_for("$('title').isContentEditable")
        _press(page, "Escape", 27)
        sid = page.eval("view.session")
        page.eval(f"document.querySelector('[data-menu=\"session:{sid}\"]').focus()")
        page.eval(f"document.querySelector('[data-menu=\"session:{sid}\"]').click()")
        page.wait_for("Boolean(document.querySelector('.pop[role=menu]'))")
        _press(page, "Escape", 27)
        page.wait_for(f"!document.querySelector('.pop') && document.activeElement.dataset.menu === 'session:{sid}'")
        page.eval("addProject('/no/such/folder')")
        page.wait_for("$('notice').textContent.includes('does not exist')")
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_the_conversation_is_not_read_out_word_by_word_and_every_button_has_a_name(tmp_path, isolated_home, page):
    srv = FakeResponses([[call("bash", 1, command="echo hi")], [say("All done.")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        page.eval("view.images.push({name: 'a.png', data: '', url: 'data:,'}); drawThumbs()")
        send(page, "do it")
        page.wait_for(f"{IDLE} && document.body.innerText.includes('All done.')")
        assert page.eval("$('log').getAttribute('aria-live')") is None
        page.wait_for("$('announce').textContent === 'The model is done.'")
        page.eval("view.images.push({name: 'b.png', data: '', url: 'data:,'}); drawThumbs()")
        nameless = page.eval("""[...document.querySelectorAll('button')]
            .filter(b => b.getClientRects().length
                         && !(b.textContent.trim() || b.getAttribute('aria-label') || b.title))
            .map(b => b.outerHTML.slice(0, 120))""")
        assert nameless == [], nameless
        assert page.eval("$('thumbs').querySelector('.image-remove').getAttribute('aria-label')") == "Remove the image b.png"
    finally:
        stop(httpd, srv)


def test_the_model_chip_opens_one_panel_at_once_with_the_models_and_the_effort(tmp_path, page, monkeypatch):
    # A gateway's model list takes seconds. The page asks for it when it opens and the server keeps it, so the
    # chip shows the models at once: a search, the list (the current one marked), a name it does not list, the effort.
    fetched = []

    def slow(cfg):
        fetched.append(1)
        time.sleep(1.5)
        return ["claude-haiku", "gpt-luna", "gpt-sol"]
    monkeypatch.setattr("freehand.ui._fetch_models", slow)
    srv = FakeResponses([[say("on luna")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    # each row says the model's name as people say it; the service's own spelling is its tooltip
    names = "[...document.querySelectorAll('.pop.models .model-list button')].map(b => b.title)"
    try:
        page.wait_for("Array.isArray(view.models)", timeout=10)          # fetched while the page was looked at
        page.eval("$('model').click()")
        assert page.eval(names) == ["claude-haiku", "gpt-luna", "gpt-sol"]      # no wait: drawn in the click
        assert page.eval("document.activeElement.type") == "search"
        assert page.eval("[...document.querySelectorAll('.pop.models .seg button')].map(b => b.textContent)") \
            == ["Low", "Medium", "High", "Extra high", "Max"][:page.eval("view.overview.efforts.length")]
        page.call("Input.insertText", {"text": "gpt"})
        assert page.eval(names) == ["gpt-luna", "gpt-sol"]
        e2e._press(page, "ArrowDown", 40)
        e2e._press(page, "Enter", 13)
        page.wait_for("!document.querySelector('.pop') && $('model').title.startsWith('gpt-sol')")
        assert page.eval("document.activeElement.id") == "input" and page.eval("view.session") is None
        page.eval("$('model').click()")                                         # again: the pick is marked
        assert page.eval("document.querySelector('.model-list button.current').title") == "gpt-sol"
        page.call("Input.insertText", {"text": "my-own-model"})
        assert page.eval("[...document.querySelectorAll('.pop.models .model-list button .name')]"
                         ".map(b => b.textContent)") == ["Use “my-own-model”"]
        e2e._press(page, "Escape", 27)
        page.wait_for("!document.querySelector('.pop')")
        assert page.eval("$('model').title").startswith("gpt-sol")              # Esc picked nothing
        assert len(fetched) == 1                                                # the server kept the list
        assert not page.exceptions, f"JS exceptions: {page.exceptions}"
    finally:
        stop(httpd, srv)


def test_before_the_list_comes_the_panel_says_so_and_fills_in(tmp_path, page, monkeypatch):
    gate = threading.Event()

    def held(cfg):
        gate.wait(10)
        return ["only-one"]
    monkeypatch.setattr("freehand.ui._fetch_models", held)
    srv = FakeResponses([])
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        page.eval("$('model').click()")
        page.wait_for("document.querySelector('.pop.models .empty')?.textContent === 'Loading models…'")
        gate.set()
        page.wait_for("document.querySelector('.pop.models .model-list button')?.title === 'only-one'")
    finally:
        gate.set()
        stop(httpd, srv)


def test_a_message_sent_while_a_chosen_project_loads_goes_there_and_its_conversation_stays_open(
        tmp_path, isolated_home, page):
    # Choosing a project takes a moment (its sessions, its state). A message sent in that moment went to the project
    # before, and the page then went back to the new project's empty start: the message seemed lost.
    srv = FakeResponses([[say("done there")]])
    first, other = tmp_path / "first", tmp_path / "other"
    first.mkdir()
    other.mkdir()
    httpd, hub = serve(first, srv.url, page)
    session.set_trust(other, True)
    try:
        page.eval("window.realApi = api; window.api = (path, body) => path.startsWith('/api/state?') "
                  "? new Promise((ok) => setTimeout(() => ok(realApi(path, body)), 700)) : realApi(path, body)")
        page.eval(f"void openFolder({json.dumps(str(other))})")
        page.eval("setInput('hello there')")
        _press(page, "Enter", 13)
        page.wait_for(f"{IDLE} && Boolean(view.session) && document.body.innerText.includes('done there')", timeout=20)
        made = session.info(session.sessions_dir() / page.eval("view.session"))
        assert os.path.realpath(session.project_path(made)) == os.path.realpath(other)
        assert os.path.realpath(page.eval("view.cwd")) == os.path.realpath(other)
        assert page.eval("document.querySelector('#log .you').textContent").startswith("hello there")
        assert page.eval("input.value") == ""
        assert not page.exceptions, page.exceptions
    finally:
        stop(httpd, srv)


def test_an_image_queued_mid_turn_is_withdrawn_restored_and_delivered(tmp_path, isolated_home, page):
    entered, release = threading.Event(), threading.Event()

    def held(body):
        entered.set()
        assert release.wait(20)
        return [call("bash", 1, command="echo hi")]

    srv = FakeResponses([held, [say("Saw the screenshot.")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        send(page, "start")
        assert entered.wait(10)
        data = base64.b64encode(PNG).decode()
        page.eval(f"attach([new File([Uint8Array.from(atob('{data}'), c => c.charCodeAt(0))], "
                  "'shot.png', {type: 'image/png'})])")
        page.wait_for("!view.sending && view.images.length === 1 && !pendingAttachments().length")
        send(page, "use this screenshot")
        page.wait_for("Boolean(document.querySelector('.note.queued .pics img'))")
        assert page.eval("view.images.length") == 0
        page.eval("document.querySelector('.note.queued .link').click()")
        page.wait_for("!view.sending && view.images.length === 1 && $('input').value === 'use this screenshot'")
        page.wait_for("!document.querySelector('.note.queued')")
        _press(page, "Enter", 13)
        page.wait_for("Boolean(document.querySelector('.note.queued .pics img'))")
        release.set()
        page.wait_for(f"{IDLE} && document.body.innerText.includes('Saw the screenshot.')", timeout=20)
        page.wait_for("Boolean(document.querySelector('.you.queued .pics img'))")
        assert not page.eval("Boolean(document.querySelector('.note.queued'))")
        assert "input_image" in json.dumps(srv.requests[1]["input"])
        page.call("Page.reload")
        page.wait_for("Boolean(document.querySelector('.you.queued .pics img'))")
        page.wait_for("document.querySelector('.you.queued .pics img').naturalWidth === 1")
    finally:
        release.set()
        stop(httpd, srv)


def test_stopping_returns_a_queued_image_to_the_composer(tmp_path, isolated_home, page):
    srv = FakeResponses([[call("bash", 1, command="echo begun; sleep 30")]])
    httpd, hub = serve(tmp_path, srv.url, page)
    try:
        send(page, "wait")
        page.wait_for("Boolean(document.querySelector('[data-kind=tool].running'))")
        data = base64.b64encode(PNG).decode()
        page.eval(f"attach([new File([Uint8Array.from(atob('{data}'), c => c.charCodeAt(0))], "
                  "'shot.png', {type: 'image/png'})])")
        page.wait_for("!view.sending && view.images.length === 1 && !pendingAttachments().length")
        send(page, "use this screenshot")
        page.wait_for("Boolean(document.querySelector('.note.queued .pics img'))")
        page.eval("api(at('interrupt'), {})")
        page.wait_for(f"{IDLE} && view.images.length === 1 && $('input').value === 'use this screenshot'")
        page.wait_for("document.querySelector('#thumbs img').naturalWidth === 1")
        assert page.eval("view.images[0].data") == data
        assert not page.eval("Boolean(document.querySelector('.note.queued'))")
    finally:
        stop(httpd, srv)
