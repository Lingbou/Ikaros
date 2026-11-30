"""Read-only projections for the persisted Agent Thread tree."""

from __future__ import annotations

import sqlite3

from ..agent_identity import AgentThreadSnapshot
from ..json_codec import loads as json_loads

_AGENT_SELECT = """
SELECT th.id, th.title, th.parent_thread_id, th.agent_parent_run_id, th.agent_path,
       th.agent_depth, th.agent_role, th.agent_nickname, th.archived_at,
       th.created_at, th.updated_at,
       latest.run_id AS latest_run_id, COALESCE(latest.status, 'idle') AS latest_run_status,
       config.config_json AS latest_run_config_json,
       (SELECT COUNT(*) FROM agent_mailbox mailbox
        WHERE mailbox.target_thread_id = th.id AND mailbox.status = 'pending')
           AS pending_mailbox_count
FROM threads th
LEFT JOIN latest_agent_runs latest ON latest.thread_id = th.id
LEFT JOIN run_configs config ON config.run_id = latest.run_id
"""

_LATEST_RUNS_CTE = """
WITH ranked_agent_runs AS (
    SELECT t.thread_id, r.id AS run_id, r.status,
           ROW_NUMBER() OVER (
               PARTITION BY t.thread_id
               ORDER BY t.ordinal DESC, r.created_at DESC, r.id DESC
           ) AS run_rank
    FROM runs r JOIN turns t ON t.id = r.turn_id
),
latest_agent_runs AS (
    SELECT thread_id, run_id, status FROM ranked_agent_runs WHERE run_rank = 1
)
"""


def root_thread_id(connection: sqlite3.Connection, thread_id: str) -> str:
    row = connection.execute(
        """
        WITH RECURSIVE ancestors(id, parent_thread_id) AS (
            SELECT id, parent_thread_id FROM threads WHERE id = ?
            UNION ALL
            SELECT t.id, t.parent_thread_id
            FROM threads t JOIN ancestors a ON t.id = a.parent_thread_id
        )
        SELECT id FROM ancestors WHERE parent_thread_id IS NULL LIMIT 1
        """,
        (thread_id,),
    ).fetchone()
    if row is None:
        raise LookupError("thread tree root was not found")
    return str(row["id"])


def agent_thread_record(
    connection: sqlite3.Connection,
    thread_id: str,
) -> AgentThreadSnapshot | None:
    row = connection.execute(
        _LATEST_RUNS_CTE
        + _AGENT_SELECT
        + """
        WHERE th.id = ? AND th.agent_path IS NOT NULL
        """,
        (thread_id,),
    ).fetchone()
    return _snapshot_from_row(row) if row is not None else None


def agent_threads_in_root(
    connection: sqlite3.Connection,
    *,
    root_thread_id: str,
    include_closed: bool,
) -> tuple[AgentThreadSnapshot, ...]:
    rows = connection.execute(
        _LATEST_RUNS_CTE
        + """,
        tree(id) AS (
            SELECT id FROM threads WHERE id = ?
            UNION ALL
            SELECT child.id FROM threads child JOIN tree ON child.parent_thread_id = tree.id
        )
        """
        + _AGENT_SELECT
        + """
        WHERE th.id IN (SELECT id FROM tree)
          AND th.agent_path IS NOT NULL
          AND (? = 1 OR th.archived_at IS NULL)
        ORDER BY th.agent_path ASC, th.id ASC
        """,
        (root_thread_id, int(include_closed)),
    ).fetchall()
    return tuple(_snapshot_from_row(row) for row in rows)


def agent_subtree(
    connection: sqlite3.Connection,
    *,
    thread_id: str,
    include_closed: bool,
) -> tuple[AgentThreadSnapshot, ...]:
    rows = connection.execute(
        _LATEST_RUNS_CTE
        + """,
        tree(id) AS (
            SELECT id FROM threads WHERE id = ?
            UNION ALL
            SELECT child.id FROM threads child JOIN tree ON child.parent_thread_id = tree.id
        )
        """
        + _AGENT_SELECT
        + """
        WHERE th.id IN (SELECT id FROM tree)
          AND th.agent_path IS NOT NULL
          AND (? = 1 OR th.archived_at IS NULL)
        ORDER BY th.agent_depth DESC, th.agent_path DESC, th.id DESC
        """,
        (thread_id, int(include_closed)),
    ).fetchall()
    return tuple(_snapshot_from_row(row) for row in rows)


def agent_thread_id_by_client_request_id(
    connection: sqlite3.Connection,
    client_request_id: str,
) -> str | None:
    row = connection.execute(
        """
        SELECT id FROM threads
        WHERE client_request_id = ? AND agent_path IS NOT NULL
        LIMIT 1
        """,
        (client_request_id,),
    ).fetchone()
    return str(row["id"]) if row is not None else None


def active_agent_child_count(
    connection: sqlite3.Connection,
    parent_run_id: str,
) -> int:
    row = connection.execute(
        _LATEST_RUNS_CTE
        + """
        SELECT COUNT(*)
        FROM threads th
        JOIN latest_agent_runs latest ON latest.thread_id = th.id
        WHERE th.agent_parent_run_id = ?
          AND th.archived_at IS NULL
          AND latest.status IN ('queued', 'running')
        """,
        (parent_run_id,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def parent_run_id_for_child_run(
    connection: sqlite3.Connection,
    child_run_id: str,
) -> str | None:
    row = connection.execute(
        """
        SELECT th.agent_parent_run_id
        FROM runs r
        JOIN turns t ON t.id = r.turn_id
        JOIN threads th ON th.id = t.thread_id
        WHERE r.id = ? AND th.agent_parent_run_id IS NOT NULL
        """,
        (child_run_id,),
    ).fetchone()
    return str(row["agent_parent_run_id"]) if row is not None else None


def agent_path_exists(connection: sqlite3.Connection, path: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM threads WHERE agent_path = ? LIMIT 1",
            (path,),
        ).fetchone()
        is not None
    )


def _snapshot_from_row(row: sqlite3.Row) -> AgentThreadSnapshot:
    provider_id: str | None = None
    model_id: str | None = None
    reasoning_effort: str | None = None
    if row["latest_run_config_json"] is not None:
        config = json_loads(str(row["latest_run_config_json"]))
        if not isinstance(config, dict):
            raise ValueError("Agent latest Run config is invalid")
        provider_id = config.get("providerId")
        model_id = config.get("modelId")
        reasoning_effort = config.get("reasoningEffort")
        if not isinstance(provider_id, str) or not isinstance(model_id, str):
            raise ValueError("Agent latest execution profile is invalid")
        if reasoning_effort is not None and not isinstance(reasoning_effort, str):
            raise ValueError("Agent latest reasoning effort is invalid")
    return AgentThreadSnapshot(
        thread_id=str(row["id"]),
        title=row["title"],
        parent_run_id=str(row["agent_parent_run_id"]),
        parent_thread_id=str(row["parent_thread_id"]),
        path=str(row["agent_path"]),
        depth=int(row["agent_depth"]),
        role=row["agent_role"],
        nickname=row["agent_nickname"],
        archived_at=row["archived_at"],
        latest_run_id=str(row["latest_run_id"]) if row["latest_run_id"] is not None else None,
        latest_run_status=str(row["latest_run_status"]),
        provider_id=provider_id,
        model_id=model_id,
        reasoning_effort=reasoning_effort,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        pending_mailbox_count=int(row["pending_mailbox_count"]),
    )


__all__ = [
    "active_agent_child_count",
    "agent_path_exists",
    "agent_subtree",
    "agent_thread_id_by_client_request_id",
    "agent_thread_record",
    "agent_threads_in_root",
    "parent_run_id_for_child_run",
    "root_thread_id",
]
