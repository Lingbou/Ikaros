"""`freehand web`'s API for what the page does beyond a turn: following another process's turn, a reply stopped
midway, images sent again, slash commands that are messages, pins and archives, a long sidebar."""
from __future__ import annotations

import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fakes import FakeResponses, say, send_sse, stream_events
from repl_driver import wait_until
from test_server import Client
from freehand import server, session
from freehand.runtime.agent import Agent

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5E"
                       "rkJggg==")


def _client(tmp_path, url):
    c = Client(tmp_path / "project")
    session.save_setting("api_base", url)
    session.set_trust(c.hub.cwd, True)
    return c


def test_a_turn_another_process_runs_is_followed_and_a_message_sent_meanwhile_is_refused(tmp_path, isolated_home):
    def slow(body):
        time.sleep(1.5)
        return [say("from the terminal")]
    srv = FakeResponses([[say("first")], slow, [say("after it")]])
    client = _client(tmp_path, srv.url)
    try:
        sid, seen = client.request("/api/sessions", {})[1]["id"], []
        at = f"/api/sessions/{sid}"
        client.events(sid, seen)
        client.request(at + "/message", {"text": "hello"})
        wait_until(lambda: any(e["type"] == "idle" for e in seen), what="the first turn")
        other = Agent(session.sessions_dir() / sid)          # the terminal, on the same session
        other.log_to_stderr = False
        other.start()
        threading.Thread(target=other.submit, args=("asked in the terminal",), daemon=True).start()
        wait_until(lambda: any(e["type"] == "external" and e["state"]["elsewhere"] for e in seen),
                   what="the page to hear of the other turn")
        status, refused = client.request(at + "/message", {"text": "me too"})
        assert status == 409 and "another Freehand window or terminal" in refused["error"]
        assert client.request("/api/state")[1]["sessions"][0]["busy"] is True     # the sidebar says it works
        wait_until(lambda: any(e["type"] == "external" and e.get("done") for e in seen), timeout=15,
                   what="the other turn to end")
        done = next(e for e in seen if e["type"] == "external" and e.get("done"))
        assert done["state"]["elsewhere"] is False
        assert [e["text"] for e in done["history"] if e["type"] == "assistant"] == ["first", "from the terminal"]
        assert client.request(at + "/message", {"text": "and now here"})[0] == 200
        wait_until(lambda: len([e for e in seen if e["type"] == "idle"]) >= 2, what="the turn here")
    finally:
        client.close()
        srv.close()
    sent = json.dumps(srv.requests[2]["input"])
    assert "asked in the terminal" in sent and "from the terminal" in sent and "me too" not in sent
    assert sent.count("<context>") == 1                       # the session's context went in once


class Stalls:
    """A Responses API that streams the start of a reply and then waits; the next request is answered at once."""

    def __init__(self):
        self.requests, self.stop = [], threading.Event()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if len(outer.requests) > 1:
                    send_sse(self, stream_events({"id": "r2", "status": "completed", "model": "fake",
                                                  "output": [say("go on")], "usage": {}}))
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for ev in ({"type": "response.created", "response": {"id": "r1", "output": []}},
                           {"type": "response.output_text.delta", "output_index": 0, "delta": "Half of a "},
                           {"type": "response.output_text.delta", "output_index": 0, "delta": "reply"}):
                    self.wfile.write(f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode())
                self.wfile.flush()
                outer.stop.wait(20)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.stop.set()
        self.httpd.shutdown()
        self.httpd.server_close()


def test_a_reply_stopped_midway_is_kept_for_the_model_and_the_history(tmp_path, isolated_home):
    srv = Stalls()
    client = _client(tmp_path, srv.url)
    try:
        sid, seen = client.request("/api/sessions", {})[1]["id"], []
        at = f"/api/sessions/{sid}"
        client.events(sid, seen)
        client.request(at + "/message", {"text": "tell me"})
        wait_until(lambda: "".join(e.get("delta", "") for e in seen if e["type"] == "text") == "Half of a reply",
                   what="the start of the reply")
        client.request(at + "/interrupt", {})
        wait_until(lambda: any(e["type"] == "idle" for e in seen), what="the stop")
        assert next(e for e in seen if e["type"] == "turn_end")["kept"] is True
        history = client.request(at)[1]["history"]
        assert [(e["type"], e.get("text"), e.get("cut")) for e in history[1:3]] == [
            ("assistant", "Half of a reply", True), ("interrupt", None, None)]
        client.request(at + "/message", {"text": "go on"})
        wait_until(lambda: len([e for e in seen if e["type"] == "idle"]) >= 2, what="the next turn")
    finally:
        client.close()
        srv.close()
    again = srv.requests[1]["input"]
    said = [i for i in again if i.get("role") == "assistant"]
    assert said and said[-1]["content"] == [{"type": "output_text", "text": "Half of a reply"}]
    assert again.index(said[-1]) < len(again) - 1             # before the message that follows it


def test_images_of_a_message_come_back_with_a_rewind_and_are_sent_again(tmp_path, isolated_home):
    srv = FakeResponses([[say("A dot.")], [say("Still a dot.")]])
    client = _client(tmp_path, srv.url)
    try:
        sid, seen = client.request("/api/sessions", {})[1]["id"], []
        at = f"/api/sessions/{sid}"
        client.events(sid, seen)
        client.request(at + "/message", {"text": "what is this?",
                                         "images": [{"name": "dot.png", "data": base64.b64encode(PNG).decode()}]})
        wait_until(lambda: any(e["type"] == "idle" for e in seen), what="the turn")
        status, back = client.request(at + "/rewind", {"n": 0, "what": "conversation"})
        assert status == 200 and back["pictures"] == ["0001.png"] and back["text"] == "what is this?"
        assert client.request(at + "/message", {"text": "x", "pictures": ["../config.json"]})[0] == 404
        assert client.request(at + "/message", {"text": back["text"], "pictures": back["pictures"]})[0] == 200
        wait_until(lambda: len([e for e in seen if e["type"] == "idle"]) >= 2, what="the turn again")
        history = client.request(at)[1]["history"]
        assert len([e for e in history if e["type"] == "user"]) == 1
        assert client.raw(f"{at}/images/{history[0]['pictures'][0]}")[1] == PNG
    finally:
        client.close()
        srv.close()
    assert '"input_image"' in json.dumps(srv.requests[1]["input"])


def test_slash_commands_that_are_messages_are_listed_and_sent_as_their_text(tmp_path, isolated_home):
    srv = FakeResponses([[say("ok")], [say("ok")]])
    client = _client(tmp_path, srv.url)
    try:
        mine = isolated_home / "commands"
        mine.mkdir(parents=True)
        (mine / "hello.md").write_text("---\ndescription: say hello\n---\nSay hello to $ARGUMENTS.\n")
        (mine / "model.md").write_text("not this one\n")                # the page's own /model stays the page's
        status, listed = client.request("/api/commands")
        names = {c["name"]: c for c in listed["commands"]}
        assert status == 200 and {"hello", "init", "review"} <= set(names) and "model" not in names
        assert names["hello"]["description"] == "say hello" and "path" not in names["hello"]
        sid, seen = client.request("/api/sessions", {})[1]["id"], []
        at = f"/api/sessions/{sid}"
        client.events(sid, seen)
        assert {c["name"] for c in client.request(f"/api/commands?session={sid}")[1]["commands"]} == set(names)
        client.request(at + "/message", {"text": "/hello the world"})
        wait_until(lambda: any(e["type"] == "idle" for e in seen), what="the turn")
        client.request(at + "/message", {"text": "/nothing-like-it stays as written"})
        wait_until(lambda: len([e for e in seen if e["type"] == "idle"]) >= 2, what="the second turn")
    finally:
        client.close()
        srv.close()
    assert "Say hello to the world." in json.dumps(srv.requests[0]["input"])
    assert "/nothing-like-it stays as written" in json.dumps(srv.requests[1]["input"])


def _listed(d, title, asked):
    session.set_title(d, title)
    (d / "messages.json").write_text(json.dumps([{"items": 0, "commit": None, "text": title, "time": asked}]))


def test_sessions_are_pinned_and_archived_and_the_sidebar_lists_every_project(tmp_path, isolated_home):
    client = Client(tmp_path / "home")
    try:
        here = client.hub.cwd
        ids = []
        for i in range(3):
            d = session.create(here, interactive=True)
            _listed(d, f"talk {i}", 1000.0 + i)
            ids.append(d.name)
        oldest, middle, newest = ids
        state = lambda q="": client.request("/api/state" + q)[1]       # noqa: E731
        assert [s["id"] for s in state()["sessions"]] == [newest, middle, oldest]
        assert client.request(f"/api/sessions/{oldest}/flag", {"name": "pinned", "on": True})[0] == 200
        assert client.request(f"/api/sessions/{middle}/flag", {"name": "archived", "on": True})[0] == 200
        assert client.request(f"/api/sessions/{middle}/flag", {"name": "starred", "on": True})[0] == 400
        listed = state()
        assert [s["id"] for s in listed["sessions"]] == [oldest, newest] and listed["sessions"][0]["pinned"]
        assert listed["projects"][0]["archived"] == 1 and listed["projects"][0]["count"] == 2
        hits = client.request("/api/search?q=talk%201")[1]["hits"]        # archived, and still found
        assert [(h["id"], h["archived"]) for h in hits] == [(middle, True)]
        assert json.loads((session.sessions_dir() / middle / "session.json").read_text())["archived"] is True
        client.request(f"/api/sessions/{middle}/flag", {"name": "archived", "on": False})
        assert len(state()["sessions"]) == 3

        # more projects than are listed at first, and a project with more sessions than are sent at first
        for i in range(server.MAX_LISTED + 2):
            folder = tmp_path / f"proj-{i:02d}"
            folder.mkdir()
            _listed(session.create(folder, interactive=True), f"in {i}", 2000.0 + i)
        crowded = tmp_path / "proj-00"
        for i in range(server.MAX_LISTED):
            _listed(session.create(crowded, interactive=True), f"more {i}", 500.0 + i)
        first = state()
        assert len(first["projects"]) == server.MAX_LISTED and first["projects_total"] == server.MAX_LISTED + 3
        every = state(f"?projects=1000&all={crowded}")
        assert len(every["projects"]) == server.MAX_LISTED + 3
        full = next(p for p in every["projects"] if p["path"] == str(crowded))
        assert len(full["sessions"]) == full["count"] == server.MAX_LISTED + 1
        found = client.request("/api/search?q=proj-0")[1]
        assert {p["name"] for p in found["projects"]} >= {"proj-00", "proj-01"} and found["hits"]  # by project name
        status, err = client.request("/api/projects", {"path": str(tmp_path / "no-such-folder")})
        assert status == 400 and err["error"].endswith("does not exist.")
    finally:
        client.close()


def test_a_service_that_needs_no_key_is_not_said_to_be_signed_out_and_models_are_listed_before_a_session(
        tmp_path, isolated_home, monkeypatch):
    srv = FakeResponses([])
    client = _client(tmp_path, srv.url)
    try:
        sid = client.request("/api/sessions", {})[1]["id"]
        account = client.request(f"/api/sessions/{sid}")[1]["state"]["account"]
        assert account == f"Using {srv.url}" and "signed in" not in account
        monkeypatch.setattr("freehand.ui.list_models", lambda cfg: ["fake-a", "fake-b"] if cfg.get("api_base") else [])
        assert client.request("/api/models") == (200, {"models": ["fake-a", "fake-b"],
                                                       "current": session.new_config(client.hub.cwd,
                                                                                     interactive=True)["model"]})
    finally:
        client.close()
        srv.close()
