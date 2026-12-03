"""No project is a persistent workspace, not the server's launch directory or a temporary folder."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from fakes import FakeResponses, call, say
from freehand import server, session
from freehand.control import Controller
from repl_driver import wait_until
from test_server import Client


@pytest.fixture()
def client(tmp_path):
    c = Client(tmp_path / "launch-project")
    try:
        yield c
    finally:
        c.close()


def record(d, text, when=1):
    (d / "messages.json").write_text(json.dumps([{"text": text, "time": when}]))
    session.set_title(d, text)


def test_workspace_is_unique_persistent_and_separate_from_session_metadata(isolated_home):
    first = session.create(None, interactive=True, overrides={"workdir": "/", "project_instructions": True})
    second = session.create(None, interactive=True)
    a, b = session.info(first), session.info(second)
    assert a["project"] is b["project"] is None
    assert Path(a["cwd"]) == isolated_home / "workspaces" / first.name
    assert Path(b["cwd"]) == isolated_home / "workspaces" / second.name
    assert a["cwd"] != b["cwd"] and Path(a["cwd"]).is_dir() and Path(b["cwd"]).is_dir()
    cfg = json.loads((first / "config.json").read_text())
    assert cfg["workdir"] == a["cwd"] and cfg["project_instructions"] is False
    assert not (Path(a["cwd"]) / "transcript.json").exists()
    output = Path(a["cwd"]) / "kept.txt"
    output.write_text("keep this")
    assert Controller(first, Path(a["cwd"])).state()["project"] is None
    session.trash(first)
    assert output.read_text() == "keep this"


def test_legacy_sessions_still_belong_to_their_folder(tmp_path):
    d = session.create(tmp_path, interactive=True)
    path = d / "session.json"
    data = json.loads(path.read_text())
    assert data.pop("project") == str(tmp_path)
    path.write_text(json.dumps(data))
    record(d, "older session")
    hub = server.Hub(tmp_path)
    assert hub.controller(d.name).state()["project"] == str(tmp_path)
    assert hub.overview(tmp_path)["no_project"]["sessions"] == []
    assert hub.projects(tmp_path)[0]["sessions"][0]["id"] == d.name


def test_no_project_api_does_not_inherit_the_launch_folder_or_ask_for_trust(client, isolated_home):
    (client.hub.cwd / "launch.txt").write_text("not in the workspace")
    assert client.request("/api/sessions", {})[1]["code"] == "needs_trust"
    status, state = client.request("/api/state?no_project=1")
    assert status == 200 and state["cwd"] is state["project"] is None
    assert not state["git"] and state["no_project"]["sessions"] == []
    assert not (isolated_home / "workspaces").exists()
    assert client.request("/api/files?no_project=1")[1]["files"] == []
    status, made = client.request("/api/sessions", {"project": None})
    assert status == 200
    c = client.hub.controller(made["id"])
    assert c.cwd != client.hub.cwd and c.state()["project"] is None
    c.shell("printf scratch > local.txt", share=False)
    assert (c.cwd / "local.txt").read_text() == "scratch"
    assert not (client.hub.cwd / "local.txt").exists()
    query = quote(str(c.cwd), safe="")
    assert client.request(f"/api/files?cwd={query}&q=local")[1]["files"] == ["local.txt"]
    assert session.trust(c.cwd) is None


def test_no_project_only_loads_personal_commands_and_skills(client, isolated_home):
    folder = client.hub.cwd
    session.set_trust(folder, True)
    for base, name in [(folder / ".freehand", "projectonly"), (isolated_home, "personal")]:
        (base / "commands").mkdir(parents=True)
        (base / "commands" / f"{name}.md").write_text(f"A {name} command")
        (base / "skills" / name).mkdir(parents=True)
        (base / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\n---\nA skill")
    names = {c["name"] for c in client.request("/api/commands?no_project=1")[1]["commands"]}
    assert "personal" in names and "projectonly" not in names
    skills = client.request("/api/settings?no_project=1")[1]["skills"]
    assert [s["name"] for s in skills] == ["personal"]
    status, data = client.request("/api/settings", {"project": None, "key": "web_theme", "value": "dark"})
    assert status == 200 and [s["name"] for s in data["skills"]] == ["personal"]
    names = {c["name"] for c in client.request("/api/commands")[1]["commands"]}
    assert "projectonly" in names


def test_no_project_group_pagination_pins_archives_and_search(client, monkeypatch):
    monkeypatch.setattr(server, "MAX_LISTED", 2)
    sessions = []
    for i in range(4):
        c = client.hub.create(None)
        record(c.dir, f"scratch {i}", i + 1)
        sessions.append(c.dir.name)
    client.hub.flag(sessions[0], "pinned", True)
    state = client.request("/api/state?no_project=1")[1]
    assert state["projects"] == []
    assert state["no_project"]["count"] == 4
    assert [s["id"] for s in state["sessions"]] == [sessions[0], sessions[3]]
    state = client.request("/api/state?no_project=1&all_no_project=1")[1]
    assert len(state["no_project"]["sessions"]) == 4
    client.hub.flag(sessions[0], "archived", True)
    state = client.request("/api/state?no_project=1")[1]
    assert state["no_project"]["count"] == 3 and state["no_project"]["archived"] == 1
    assert client.request("/api/archived?no_project=1")[1]["hits"][0]["id"] == sessions[0]
    hits = client.request("/api/search?no_project=1&q=scratch")[1]["hits"]
    assert len(hits) == 4 and {s["project"] for s in hits} == {"No project"}
    assert len(client.hub.search("no project")) == 4
    # An already-running first message belongs here before it is in all_sessions().
    c = client.hub.create(None)
    c.busy = True
    try:
        assert client.hub.overview(None)["no_project"]["count"] == 4
    finally:
        c.busy = False


def test_model_runs_in_workspace_and_reopen_and_branches_keep_it(client):
    srv = FakeResponses([[call("bash", 1, command="pwd; printf made > result.txt")], [say("Saved result.txt.")]])
    try:
        session.save_setting("api_base", srv.url)
        sid = client.request("/api/sessions", {"project": None})[1]["id"]
        c = client.hub.controller(sid)
        # Even if files are later put there, No project's project instructions stay disabled.
        (c.cwd / "AGENTS.md").write_text("DO NOT LOAD THIS PROJECT INSTRUCTION")
        assert client.request(f"/api/sessions/{sid}/message", {"text": "make a file"})[0] == 200
        wait_until(lambda: not c.busy, what="workspace turn")
        assert (c.cwd / "result.txt").read_text() == "made"
        text = srv.requests[0]["input"][0]["content"][0]["text"]
        assert f"cwd: {c.cwd}" in text and "DO NOT LOAD THIS" not in text
        assert c.state()["undo_off"] is None
        reopened = server.Hub(client.hub.cwd).controller(sid)
        assert reopened.cwd == c.cwd and reopened.state()["project"] is None
        assert reopened.agent.cfg["workdir"] == str(c.cwd)
        for branch in [session.fork(c.dir), c.branch(0)]:
            info = session.info(branch)
            assert info["project"] is None and info["cwd"] == str(c.cwd)
            assert json.loads((branch / "config.json").read_text())["workdir"] == str(c.cwd)
        session.trash(c.dir)
        assert (c.cwd / "result.txt").read_text() == "made"
        assert server.Hub(client.hub.cwd).controller(branch.name).cwd == c.cwd
    finally:
        srv.close()
