"""Workbench actions are offline, user-triggered, scoped and recoverable."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import time
from urllib.parse import quote

import pytest

from freehand import session, workbench, workbench_state
from freehand.runtime import auth
from freehand.snapshots import SnapshotError
from repl_driver import wait_until
from test_server import Client


@pytest.fixture()
def client(tmp_path):
    c = Client(tmp_path / "project")
    session.set_trust(c.hub.cwd, True)
    yield c
    c.close()


def create(client, no_project=False):
    status, data = client.request("/api/sessions", {"project": None} if no_project else {})
    assert status == 200, data
    return data["id"]


def get(client, action, sid=None, **data):
    args = {**({"session": sid} if sid else {}), **data}
    query = "&".join(f"{key}={quote(str(value))}" for key, value in args.items())
    return client.request(f"/api/workbench/{action}?{query}")


def post(client, route, sid=None, **data):
    return client.request(f"/api/workbench/{route}", {"session": sid, **data})


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           "-c", "commit.gpgsign=false", *args], cwd=cwd, capture_output=True,
                          text=True, check=True).stdout


def test_state_survives_server_ports_and_merges_separate_drafts(client, tmp_path):
    assert post(client, "state", changes={"freehand.drafts": {"a": "first"}, "freehand.sideWidth": "333"})[0] == 200
    assert post(client, "state", changes={"freehand.drafts": {"b": "second"}})[0] == 200
    assert post(client, "state", changes={"freehand.drafts": {"a": "new"}})[0] == 200
    other = Client(tmp_path / "another")
    try:
        data = get(other, "state")[1]
        assert json.loads(data["freehand.drafts"]) == {"a": "new", "b": "second"}
        assert data["freehand.sideWidth"] == "333" and client.base != other.base
        assert other.request("/api/workbench/state", token=False)[0] == 403
        assert other.request("/api/workbench/state", {"changes": {}}, headers={"Origin": "https://bad.test"})[0] == 403
        assert post(other, "state", changes={"not-a-preference": "x"})[0] == 400
        assert (auth.home() / "workbench.sqlite3").stat().st_mode & 0o777 == 0o600
    finally:
        other.close()
    assert post(client, "state", changes={"freehand.drafts": {"a": None}})[0] == 200
    assert json.loads(get(client, "state")[1]["freehand.drafts"]) == {"b": "second"}


def test_explorer_independent_of_replies_and_symlink_boundaries(client, tmp_path):
    sid = create(client, True)
    cwd = client.hub.controller(sid).cwd
    (cwd / "notes").mkdir()
    (cwd / "notes" / "report.csv").write_text('name,value\n"A,B","<script>"\n', encoding="utf-8")
    (cwd / "outside").symlink_to(tmp_path)
    status, data = get(client, "files", sid)
    assert status == 200 and [f["name"] for f in data["items"]] == ["notes"]
    assert get(client, "files", sid, path="outside")[0] == 403
    assert get(client, "files", sid, path="../")[0] == 403
    info = client.request(f"/api/sessions/{sid}/file-preview?path=notes/report.csv")[1]
    assert info["kind"] == "csv" and info["rows"][1] == ["A,B", "<script>"]
    assert not (client.hub.cwd / "notes").exists()
    assert get(client, "files", sid, root="session")[1]["root"].endswith(sid)


def test_pdf_is_data_only_with_size_and_magic_checks(client):
    sid = create(client)
    path = client.hub.cwd / "report.pdf"
    path.write_bytes(b"%PDF-1.4\n%%EOF")
    assert client.request(f"/api/sessions/{sid}/file-preview?path=report.pdf")[1]["kind"] == "pdf"
    headers, data = client.raw(f"/api/sessions/{sid}/pdf?path=report.pdf")
    assert data == path.read_bytes() and headers["Content-Type"] == "application/pdf"
    assert "sandbox" in headers["Content-Security-Policy"]
    path.write_text("<script>evil()</script>")
    assert client.request(f"/api/sessions/{sid}/pdf?path=report.pdf")[0] == 415
    path.write_bytes(b"%PDF-" + b"x" * 30_000_000)
    assert client.request(f"/api/sessions/{sid}/file-preview?path=report.pdf")[0] == 413


def test_export_and_project_promotion_preserve_old_context(client, tmp_path):
    sid = create(client, True)
    c = client.hub.controller(sid)
    (c.cwd / "a.txt").write_text("hello")
    old_cfg = (c.dir / "config.json").read_bytes()
    c.agent.save_transcript()
    old_transcript = (c.dir / "transcript.json").read_bytes()
    target = tmp_path / "copy.txt"
    assert post(client, "save-as", sid, path="a.txt", destination=str(target))[0] == 200
    assert target.read_text() == "hello"
    assert post(client, "save-as", sid, path="a.txt", destination=str(target))[0] == 409
    project = tmp_path / "promoted"
    assert post(client, "promote", sid, destination=str(project))[0] == 200
    assert (project / "a.txt").read_text() == "hello" and (c.cwd / "a.txt").exists()
    assert (c.dir / "config.json").read_bytes() == old_cfg
    assert (c.dir / "transcript.json").read_bytes() == old_transcript
    assert session.trust(project) is None


def test_empty_and_trashed_sessions_keep_workspace_ownership(client):
    sid = create(client, True)
    cwd = client.hub.controller(sid).cwd
    (cwd / "asset").write_bytes(b"12345")
    row = get(client, "workspaces")[1]["items"][0]
    assert row["owners"][0]["id"] == sid and row["bytes"] == 5
    assert post(client, "cleanup", id=cwd.name, confirm=cwd.name)[0] == 409
    client.request(f"/api/sessions/{sid}/delete", {})
    row = get(client, "workspaces")[1]["items"][0]
    assert row["owners"][0]["trash"]
    assert post(client, "cleanup", id=cwd.name, confirm=cwd.name)[0] == 409
    assert post(client, "restore", id=sid)[1]["id"] == sid
    assert (session.sessions_dir() / sid).is_dir() and (cwd / "asset").read_bytes() == b"12345"
    client.request(f"/api/sessions/{sid}/delete", {})
    assert post(client, "purge", id=sid, confirm="wrong")[0] == 400
    assert post(client, "purge", id=sid, confirm=sid)[0] == 200
    assert post(client, "cleanup", id=cwd.name, confirm=cwd.name)[0] == 200
    assert not cwd.exists()


def test_mcp_quotes_advanced_settings_and_skill_management(client):
    assert client.request("/api/mcp", {"name": "space", "command_line": '"/path with spaces/server" "one two" ""',
                                       "pairs_line": 'HOME="a b" ARG="a=b"'})[0] == 200
    spec = session.read_settings()["mcp_servers"]["space"]
    assert spec == {"command": "/path with spaces/server", "args": ["one two", ""], "env": {"HOME": "a b",
      "ARG": "a=b"}}
    assert client.request("/api/mcp", {"name": "bad", "command_line": '"unterminated'})[0] == 400
    config = {"provider": "openai-chat", "api_base": "https://gateway.example/v1", "api_key_env": "CUSTOM_API_KEY",
              "request_extra": {"temperature": 0.1}, "bash_timeout_s": 30}
    assert post(client, "advanced", values=config)[0] == 200
    assert get(client, "advanced")[1]["values"]["request_extra"] == {"temperature": 0.1}
    for value in ("http://remote.example/v1", "https://user:password@example.com", "file:///tmp/api"):
        assert post(client, "advanced", values={"api_base": value})[0] == 400
    assert post(client, "advanced", values={"unknown": True})[0] == 400
    assert post(client, "skill", name="writer", text="# Writer\nUseful skill")[0] == 200
    assert post(client, "skill", name="writer", text="replacement")[0] == 409
    assert post(client, "skill", name="writer", text="replacement", replace=True)[0] == 200
    assert get(client, "skills")[1]["items"][0]["text"] == "replacement"
    assert post(client, "skill", name="../escape", text="bad")[0] == 400
    assert post(client, "skill", name="writer", remove=True, confirm=True)[0] == 200
    assert not get(client, "skills")[1]["items"]


def test_git_operations_and_isolated_worktree(client):
    sid = create(client)
    cwd = client.hub.cwd
    git(cwd, "init", "-b", "main")
    (cwd / "a space.txt").write_text("first\n")
    assert post(client, "git", sid, action="stage", paths=["a space.txt"])[0] == 200
    assert get(client, "git", sid)[1]["files"][0]["index"] == "A"
    assert post(client, "git", sid, action="unstage", paths=["a space.txt"])[0] == 200
    assert get(client, "git", sid)[1]["files"][0]["index"] == "?"
    git(cwd, "add", ".")
    git(cwd, "commit", "-m", "initial")
    (cwd / "a space.txt").write_text("second\n")
    diff = get(client, "git-diff", sid, path="a space.txt")[1]
    assert "+second" in diff["patch"] and "-first" in diff["patch"]
    assert post(client, "git", sid, action="discard", paths=["a space.txt"])[0] == 400
    assert post(client, "git", sid, action="discard", paths=["a space.txt"], confirm=True)[0] == 200
    assert (cwd / "a space.txt").read_text() == "first\n"
    assert post(client, "git", sid, action="stage", paths=["../outside"])[0] == 403
    status, new = post(client, "git", sid, action="worktree-add", branch="task-isolated")
    assert status == 200, new
    path = Path(new["path"])
    assert path.is_dir() and path != cwd
    (path / "a space.txt").write_text("isolated\n")
    assert (cwd / "a space.txt").read_text() == "first\n"
    assert post(client, "git", sid, action="worktree-remove", path=str(path), confirm=True)[0] == 409
    git(path, "restore", "a space.txt")
    assert post(client, "git", sid, action="worktree-remove", path=str(path), confirm=True)[0] == 200
    assert not path.exists()


def test_terminal_interaction_interrupt_and_owner_isolation(client):
    sid, other = create(client), create(client, True)
    status, terminal = post(client, "terminal", sid, action="start")
    assert status == 200, terminal
    tid = terminal["id"]
    assert post(client, "terminal", other, action="input", id=tid, text="echo wrong\n")[0] == 404
    assert post(client, "terminal", sid, action="input", id=tid, text="printf 'term-%s\\n' ready\n")[0] == 200
    def output():
        return get(client, "terminals", sid, id=tid)[1]["items"][0]["output"]
    wait_until(lambda: "term-ready" in output(), what="interactive terminal output")
    assert post(client, "terminal", sid, action="resize", id=tid, rows=40, cols=110)[0] == 200
    post(client, "terminal", sid, action="input", id=tid, text="sleep 30\n")
    time.sleep(0.2)
    assert post(client, "terminal", sid, action="input", id=tid, text="\x03")[0] == 200
    post(client, "terminal", sid, action="input", id=tid, text="printf 'after-%s\\n' interrupt\n")
    wait_until(lambda: "after-interrupt" in output(), what="terminal interrupt")
    assert post(client, "terminal", sid, action="close", id=tid)[0] == 200
    assert not get(client, "terminals", sid)[1]["items"]
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0


def test_safe_undo_preserves_other_files_and_refuses_same_file_edit(client):
    sid = create(client)
    c = client.hub.controller(sid)
    file = c.cwd / "mine.txt"
    file.write_text("before")
    commit = c.snaps.checkpoint("turn A")
    file.write_text("after A")
    c.report_changes(commit)
    (c.cwd / "external.txt").write_text("not the model")
    assert client.request(f"/api/sessions/{sid}/undo", {})[0] == 200
    assert file.read_text() == "before" and (c.cwd / "external.txt").read_text() == "not the model"
    commit = c.snaps.checkpoint("another A")
    file.write_text("A")
    c.report_changes(commit)
    file.write_text("later editor")
    status, data = client.request(f"/api/sessions/{sid}/undo", {})
    assert status == 409 and "changed after" in data["error"]
    assert file.read_text() == "later editor"


def test_safe_undo_refuses_ambiguous_overlapping_turns(client):
    a, b = [client.hub.controller(create(client)) for _ in range(2)]
    ca = a.snaps.checkpoint("A start")
    cb = b.snaps.checkpoint("B start")
    (a.cwd / "shared.txt").write_text("overlap")
    b.report_changes(cb)
    a.report_changes(ca)
    with pytest.raises(SnapshotError, match="overlapped"):
        a.snaps.undo()
    assert (a.cwd / "shared.txt").read_text() == "overlap"


def test_health_invalid_config_backup_and_no_model_calls(client):
    session.settings_path().write_text("{broken")
    data = get(client, "health")[1]
    assert not data["config_ok"] and data["git"]
    assert client.request("/api/sessions", {"project": None})[0] == 409
    status, done = post(client, "repair-config", confirm=True)
    assert status == 200 and Path(done["backup"]).read_text() == "{broken"
    assert session.read_settings() == {} and get(client, "health")[1]["config_ok"]
    assert get(client, "usage")[1]["items"] == []
    assert get(client, "tasks")[1]["items"] == []
    assert get(client, "not-a-route")[0] == 409


def test_state_bad_values_are_transactional():
    workbench_state.patch({"freehand.drafts": {"A": "kept"}})
    with pytest.raises(ValueError):
        workbench_state.patch({"freehand.drafts": {"A": "bad"}, "freehand.large": 123})
    assert json.loads(workbench_state.read()["freehand.drafts"])["A"] == "kept"
    with pytest.raises(workbench.WorkbenchError):
        workbench.parse_mcp("test", "missing-equals")


def test_out_of_order_unload_writes_cannot_replace_newer_draft():
    workbench_state.patch({"freehand.drafts": {"A": "new"}}, "tab", 2)
    workbench_state.patch({"freehand.drafts": {"A": "old", "B": "other"}}, "tab", 1)
    assert json.loads(workbench_state.read()["freehand.drafts"]) == {"A": "new", "B": "other"}
    workbench_state.patch({"freehand.drafts": {"A": None}}, "tab", 3)
    workbench_state.patch({"freehand.drafts": {"A": "new"}}, "tab", 2)
    assert json.loads(workbench_state.read()["freehand.drafts"]) == {"B": "other"}


def test_explicit_project_move_leaves_original_context_and_empty_folder(client, tmp_path):
    sid = create(client, True)
    c = client.hub.controller(sid)
    (c.cwd / "a.txt").write_text("move me")
    destination = tmp_path / "moved-project"
    assert post(client, "promote", sid, destination=str(destination), move=True)[0] == 400
    status, data = post(client, "promote", sid, destination=str(destination), move=True, confirm=True)
    assert status == 200 and not data["original_kept"]
    assert (destination / "a.txt").read_text() == "move me" and c.cwd.is_dir() and not list(c.cwd.iterdir())
    assert session.info(c.dir)["cwd"] == str(c.cwd)


def test_legacy_or_unfinished_undo_is_not_assumed_to_be_this_sessions_work(client):
    sid = create(client)
    c = client.hub.controller(sid)
    c.snaps.checkpoint("no recorded turn end")
    (c.cwd / "external.txt").write_text("unknown authorship")
    status, data = client.request(f"/api/sessions/{sid}/undo", {})
    assert status == 409 and "authorship" in data["error"]
    assert (c.cwd / "external.txt").read_text() == "unknown authorship"


def test_git_commit_branch_remote_configuration_and_history(client):
    sid = create(client)
    cwd = client.hub.cwd
    git(cwd, "init", "-b", "main")
    git(cwd, "config", "user.name", "Workbench test")
    git(cwd, "config", "user.email", "workbench@example.invalid")
    git(cwd, "config", "commit.gpgsign", "false")
    git(cwd, "config", "core.hooksPath", str(cwd / "no-hooks"))
    (cwd / "note.txt").write_text("hello\n")
    assert post(client, "git", sid, action="stage", paths=["note.txt"])[0] == 200
    assert post(client, "git", sid, action="commit", message="Workbench commit")[0] == 200
    state = get(client, "git", sid)[1]
    sha = state["log"].split("\t")[0]
    assert "+hello" in get(client, "git-commit", sid, commit=sha)[1]["patch"]
    assert get(client, "git-commit", sid, commit="--help")[0] == 400
    assert post(client, "git", sid, action="branch", branch="review")[0] == 200
    assert post(client, "git", sid, action="switch", branch="main")[0] == 200
    assert post(client, "git", sid, action="branch-delete", branch="review", confirm=True)[0] == 200
    assert post(client, "git", sid, action="remote-add", name="origin", url="https://example.invalid/repo.git",
                confirm=True)[0] == 200
    assert get(client, "git", sid)[1]["remotes"] == ["origin"]
    assert post(client, "git", sid, action="remote-remove", name="origin", confirm=True)[0] == 200
    assert not get(client, "git", sid)[1]["remotes"]
    assert post(client, "git", sid, action="remote-add", name="bad", url="ext::echo bad", confirm=True)[0] == 400
    assert post(client, "git", sid, action="push")[0] == 400  # no network operation without an explicit user action


def test_editor_argv_and_busy_folder_writes(client, monkeypatch):
    sid = create(client)
    c = client.hub.controller(sid)
    (c.cwd / "a space.py").write_text("pass\n")
    calls = []
    monkeypatch.setattr(workbench, "run", lambda cwd, args, timeout=20: calls.append(args) or "")
    assert post(client, "editor", sid, editor="code", path="a space.py", line=7)[0] == 200
    assert calls == [["code", "--goto", str(c.cwd / "a space.py") + ":7"]]
    assert post(client, "editor", sid, editor="arbitrary-executable")[0] == 400
    c.busy = True
    try:
        assert post(client, "save-as", sid, path="a space.py", destination=str(c.cwd.parent / "out"))[0] == 409
    finally:
        c.busy = False


def test_app_inbox_keeps_outcomes_and_usage_is_local(client):
    from test_no_project import record
    sid = create(client, True)
    c = client.hub.controller(sid)
    record(c.dir, "Failed task", 1)
    c.emit({"type": "turn_end", "status": "error"})
    client.hub.controllers.pop(sid)
    rows = get(client, "tasks")[1]["items"]
    assert rows[0]["id"] == sid and rows[0]["status"] == "error"
    assert get(client, "usage")[1]["items"][0]["id"] == sid


def test_active_terminal_keeps_its_session_and_workspace(client, tmp_path):
    sid = create(client, True)
    t = post(client, "terminal", sid, action="start")[1]["id"]
    try:
        assert client.request(f"/api/sessions/{sid}/delete", {})[0] == 409
        assert post(client, "promote", sid, destination=str(tmp_path / "move"), move=True, confirm=True)[0] == 409
        assert client.hub.idle_for() == 0
        assert client.request("/api/ping")[1]["busy"]
    finally:
        post(client, "terminal", sid, action="close", id=t)
    assert client.request(f"/api/sessions/{sid}/delete", {})[0] == 200


def test_compaction_settings_defaults_validation_and_current_session(client):
    sid = create(client)
    config = {"enabled": True, "threshold_tokens": 100000, "reserve_tokens": 16384, "keep_recent_tokens": 20000,
              "model_overrides": {"anthropic/claude-opus-5-5": {"threshold_tokens": 150000}}}
    assert not client.hub.controller(sid).agent.cfg["compaction"]["enabled"]
    assert post(client, "advanced", values={"compaction": config})[0] == 200
    assert get(client, "advanced")[1]["values"]["compaction"] == config
    assert session.new_config(client.hub.cwd, interactive=True)["compaction"] == config
    assert not client.hub.controller(sid).agent.cfg["compaction"]["enabled"]
    for value in (True, {"enabled": "true"}, {"threshold_tokens": -1}, {"model_overrides": {"x": {}}}):
        assert post(client, "advanced", values={"compaction": value})[0] == 400
        assert client.request(f"/api/sessions/{sid}/config", {"key": "compaction", "value": value})[0] == 409
    status, data = client.request(f"/api/sessions/{sid}/config", {"key": "compaction", "value": config})
    assert status == 200 and data["state"]["compaction"] == config
    controller = client.hub.controller(sid)
    assert json.loads((controller.dir / "config.json").read_text())["compaction"] == config
    controller.busy = True
    try:
        controller.configure("compaction", {"enabled": False})
        assert controller.agent.cfg["compaction"]["enabled"]
        assert controller.pending["compaction"] == {"enabled": False}
    finally:
        controller.busy = False
    assert controller.agent.meta["model_calls"] == 0
