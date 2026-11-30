from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from ikaros_runtime.agent_identity import AgentIdentity
from ikaros_runtime.storage import SqliteRuntimeStore
from ikaros_runtime.storage import schema as storage_schema


def test_fresh_database_creates_one_canonical_schema(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        version = int(store._connection.execute("PRAGMA user_version").fetchone()[0])
        tables = {
            row["name"]
            for row in store._connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        event_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(events)")
        }
        thread_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(threads)")
        }
        run_columns = {row["name"] for row in store._connection.execute("PRAGMA table_info(runs)")}
        usage_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(model_usages)")
        }
        run_input_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(run_configs)")
        }
        model_step_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(model_calls)")
        }
        item_columns = {
            row["name"] for row in store._connection.execute("PRAGMA table_info(items)")
        }
        notice_columns = {
            row["name"]
            for row in store._connection.execute("PRAGMA table_info(agent_notices)")
        }
        mailbox_columns = {
            row["name"]
            for row in store._connection.execute("PRAGMA table_info(agent_mailbox)")
        }
        budget_columns = {
            row["name"]
            for row in store._connection.execute("PRAGMA table_info(agent_tree_budgets)")
        }
        indexes = {
            row["name"]
            for row in store._connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            ).fetchall()
        }

        assert version == storage_schema.SCHEMA_VERSION
        assert {
            "events",
            "threads",
            "branches",
            "turns",
            "runs",
            "run_configs",
            "context_revisions",
            "process_sessions",
            "model_calls",
            "items",
            "model_usages",
            "file_changes",
            "agent_notices",
            "agent_mailbox",
            "agent_tree_budgets",
        } <= tables
        assert {"turn_id", "run_id", "item_id", "schema_version"} <= event_columns
        assert {
            "notice_id",
            "seq",
            "thread_id",
            "after_turn_id",
            "child_thread_id",
            "child_run_id",
            "status",
            "content",
        } <= notice_columns
        assert {
            "root_thread_id",
            "max_total_tokens",
            "max_model_calls",
            "max_wall_seconds",
            "max_active_agents",
            "created_at",
        } == budget_columns
        assert {
            "message_id",
            "seq",
            "target_thread_id",
            "source_thread_id",
            "source_task_name",
            "content",
            "client_request_id",
            "status",
            "consumed_run_id",
            "consumed_event_seq",
            "consumed_by_followup_request_id",
        } <= mailbox_columns
        assert {
            "client_request_id",
            "workspace_json",
            "archived_at",
            "title_source",
            "parent_thread_id",
            "agent_parent_run_id",
            "agent_path",
            "agent_depth",
            "agent_role",
            "agent_nickname",
        } <= thread_columns
        assert "agent_json" not in thread_columns
        assert {
            "client_request_id",
            "execution_policy",
            "started_at",
            "reason_code",
        } <= run_columns
        assert {
            "thread_id",
            "turn_id",
            "run_id",
            "call_ordinal",
            "step_ordinal",
            "provider_id",
            "model_id",
            "activity_date",
            "completed_at",
            "total_tokens",
        } <= usage_columns
        assert {
            "run_id",
            "config_json",
        } == run_input_columns
        assert {
            "run_id",
            "call_ordinal",
            "step_ordinal",
            "input_json",
            "purpose",
            "prepared_at",
            "outcome",
            "reason_code",
            "response_model_id",
            "request_id",
            "usage_json",
            "activity_date",
            "finished_at",
        } == model_step_columns
        assert "data_json" in item_columns
        assert {
            "events_thread_seq_idx",
            "events_run_seq_idx",
            "events_one_settled_per_run",
            "threads_client_request_id_idx",
            "threads_parent_idx",
            "threads_agent_path_idx",
            "threads_agent_parent_run_idx",
            "threads_active_catalog_order_idx",
            "threads_archived_catalog_order_idx",
            "branches_default_thread_idx",
            "runs_client_request_id_idx",
            "runs_turn_history_idx",
            "items_turn_context_idx",
            "model_usages_completed_at_idx",
            "model_usages_activity_date_idx",
            "model_calls_execution_step_idx",
            "agent_mailbox_pending_idx",
            "agent_mailbox_consumed_request_idx",
        } <= indexes
    finally:
        store.close()


def test_current_database_reopens_without_rewriting_state(tmp_path: Path) -> None:
    database_path = tmp_path / "state.db"
    first = SqliteRuntimeStore(database_path)
    try:
        expected = first.create_thread("Persistent")
    finally:
        first.close()

    reopened = SqliteRuntimeStore(database_path)
    try:
        page = reopened.list_thread_page(cursor=None, limit=50)
        assert page.threads == (expected[0],)
        assert page.snapshot_seq == expected[1].seq
        assert (
            int(reopened._connection.execute("PRAGMA user_version").fetchone()[0])
            == storage_schema.SCHEMA_VERSION
        )
    finally:
        reopened.close()


def test_agent_tree_columns_are_normalized_and_path_is_unique(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        parent, _ = store.create_thread("Parent")
        identity = AgentIdentity(
            parent_run_id="run_parent",
            parent_thread_id=parent.id,
            path="root/normalized-child",
            depth=1,
            role="worker",
            nickname="Normalized child",
        )
        child, _, created = store.create_thread_once(
            "Normalized child",
            "agent-thread:replay",
            origin="agent",
            agent=identity,
        )
        assert created is True

        row = store._connection.execute(
            """
            SELECT parent_thread_id, agent_parent_run_id, agent_path, agent_depth,
                   agent_role, agent_nickname
            FROM threads WHERE id = ?
            """,
            (child.id,),
        ).fetchone()
        assert row is not None
        assert tuple(row) == (
            parent.id,
            "run_parent",
            "root/normalized-child",
            1,
            "worker",
            "Normalized child",
        )
        assert store.agent_identity(child.id) == identity
        replay, _event, replayed = store.create_thread_once(
            "Normalized child",
            "agent-thread:replay",
            origin="agent",
            agent=identity,
        )
        assert replay.id == child.id
        assert replayed is False

        with pytest.raises(LookupError):
            store.create_thread_once(
                "Normalized child",
                "agent-thread:replay",
                origin="agent",
                agent=AgentIdentity(
                    parent_run_id="run_parent",
                    parent_thread_id=parent.id,
                    path="root/normalized-child",
                    depth=1,
                    role="worker",
                    nickname="Different nickname",
                ),
            )

        with pytest.raises(sqlite3.IntegrityError):
            store.create_thread(
                "Duplicate path",
                origin="agent",
                agent=AgentIdentity(
                    parent_run_id="run_parent",
                    parent_thread_id=parent.id,
                    path="root/normalized-child",
                    depth=1,
                    role="worker",
                    nickname="Duplicate path",
                ),
            )
    finally:
        store.close()


@pytest.mark.parametrize("version", [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 999])
def test_non_current_schema_version_requires_explicit_reset(
    tmp_path: Path,
    version: int,
) -> None:
    database_path = tmp_path / "state.db"
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("CREATE TABLE sentinel(value TEXT NOT NULL)")
        connection.execute("INSERT INTO sentinel(value) VALUES ('preserve-me')")
        connection.execute(f"PRAGMA user_version = {version}")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(RuntimeError, match="incompatible; reset required"):
        SqliteRuntimeStore(database_path)

    connection = sqlite3.connect(database_path)
    try:
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == version
        assert connection.execute("SELECT value FROM sentinel").fetchone()[0] == "preserve-me"
    finally:
        connection.close()


def test_unversioned_nonempty_database_requires_explicit_reset(tmp_path: Path) -> None:
    database_path = tmp_path / "state.db"
    connection = sqlite3.connect(database_path)
    try:
        connection.execute("CREATE TABLE sentinel(value TEXT NOT NULL)")
        connection.execute("INSERT INTO sentinel(value) VALUES ('preserve-me')")
        connection.commit()
    finally:
        connection.close()

    with pytest.raises(RuntimeError, match="incompatible; reset required"):
        SqliteRuntimeStore(database_path)

    connection = sqlite3.connect(database_path)
    try:
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == 0
        assert connection.execute("SELECT value FROM sentinel").fetchone()[0] == "preserve-me"
    finally:
        connection.close()


def test_failed_fresh_schema_creation_rolls_back_everything(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "state.db"
    monkeypatch.setattr(
        storage_schema,
        "_CANONICAL_SCHEMA",
        """
        CREATE TABLE schema_probe(id INTEGER PRIMARY KEY);
        THIS IS NOT VALID SQL;
        """,
    )

    with pytest.raises(sqlite3.OperationalError):
        SqliteRuntimeStore(database_path)

    connection = sqlite3.connect(database_path)
    try:
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        probe = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_probe'"
        ).fetchone()

        assert version == 0
        assert probe is None
    finally:
        connection.close()
