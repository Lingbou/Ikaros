"""Persistence and aggregate resource queries for Agent-tree budgets."""

from __future__ import annotations

import sqlite3

from ..agent_budget import (
    AgentTreeBudget,
    AgentTreeBudgetSnapshot,
    AgentTreeResources,
    exceeded_reasons,
)
from ..domain import utc_now
from .agent_threads import root_thread_id

_TREE_CTE = """
WITH RECURSIVE tree_threads(id) AS (
    SELECT id FROM threads WHERE id = ?
    UNION ALL
    SELECT child.id
    FROM threads child JOIN tree_threads tree ON child.parent_thread_id = tree.id
),
run_scope(id, thread_id, status, created_at, started_at, settled_at) AS (
    SELECT run.id, turn.thread_id, run.status, run.created_at, run.started_at, run.settled_at
    FROM runs run
    JOIN turns turn ON turn.id = run.turn_id
    JOIN tree_threads tree ON tree.id = turn.thread_id
)
"""


def insert_agent_tree_budget(
    connection: sqlite3.Connection,
    *,
    root_thread_id: str,
    budget: AgentTreeBudget,
    created_at: str,
) -> None:
    connection.execute(
        """
        INSERT INTO agent_tree_budgets(
            root_thread_id, max_total_tokens, max_model_calls,
            max_wall_seconds, max_active_agents, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            root_thread_id,
            budget.max_total_tokens,
            budget.max_model_calls,
            budget.max_wall_seconds,
            budget.max_active_agents,
            created_at,
        ),
    )


def get_agent_tree_budget(
    connection: sqlite3.Connection,
    root_thread_id: str,
) -> AgentTreeBudget:
    row = connection.execute(
        """
        SELECT max_total_tokens, max_model_calls, max_wall_seconds, max_active_agents
        FROM agent_tree_budgets WHERE root_thread_id = ?
        """,
        (root_thread_id,),
    ).fetchone()
    if row is None:
        return AgentTreeBudget()
    return AgentTreeBudget(
        max_total_tokens=row["max_total_tokens"],
        max_model_calls=row["max_model_calls"],
        max_wall_seconds=row["max_wall_seconds"],
        max_active_agents=row["max_active_agents"],
    )


def aggregate_agent_tree_resources(
    connection: sqlite3.Connection,
    *,
    root_thread_id: str,
    now: str | None = None,
) -> AgentTreeResources:
    timestamp = now or utc_now()
    run_row = connection.execute(
        _TREE_CTE
        + """
        SELECT
            COUNT(*) AS run_count,
            SUM(CASE WHEN status IN ('queued', 'running') THEN 1 ELSE 0 END)
                AS active_run_count,
            COALESCE(SUM(
                CASE
                    WHEN status IN ('queued', 'running') THEN MAX(
                        0,
                        julianday(?) - julianday(COALESCE(started_at, created_at))
                    )
                    WHEN settled_at IS NOT NULL THEN MAX(
                        0,
                        julianday(settled_at) - julianday(COALESCE(started_at, created_at))
                    )
                    ELSE 0
                END
            ), 0) * 86400.0 AS elapsed_seconds
        FROM run_scope
        """,
        (root_thread_id, timestamp),
    ).fetchone()
    usage_row = connection.execute(
        _TREE_CTE
        + """
        SELECT
            COUNT(call.call_ordinal) AS model_calls,
            COALESCE(SUM(usage.input_tokens), 0) AS input_tokens,
            COALESCE(SUM(usage.output_tokens), 0) AS output_tokens,
            COALESCE(SUM(usage.cached_input_tokens), 0) AS cached_input_tokens,
            COALESCE(SUM(usage.reasoning_output_tokens), 0) AS reasoning_output_tokens,
            COALESCE(SUM(usage.total_tokens), 0) AS total_tokens
        FROM run_scope scope
        LEFT JOIN model_calls call ON call.run_id = scope.id
        LEFT JOIN model_usages usage
          ON usage.run_id = call.run_id AND usage.call_ordinal = call.call_ordinal
        """,
        (root_thread_id,),
    ).fetchone()
    tree_row = connection.execute(
        _TREE_CTE
        + """
        SELECT
            MAX(0, (SELECT COUNT(*) FROM tree_threads) - 1) AS agent_count,
            (
                SELECT COUNT(DISTINCT scope.thread_id)
                FROM run_scope scope
                JOIN threads thread ON thread.id = scope.thread_id
                WHERE thread.origin = 'agent'
                  AND scope.status IN ('queued', 'running')
            ) AS active_agent_count,
            (
                SELECT COALESCE(SUM(
                    (SELECT COUNT(*) FROM agent_mailbox mailbox
                     WHERE mailbox.target_thread_id = tree.id
                       AND mailbox.status = 'pending')
                ), 0)
                FROM tree_threads tree
            ) AS pending_mailbox_count
        """,
        (root_thread_id,),
    ).fetchone()
    if run_row is None or usage_row is None or tree_row is None:
        raise RuntimeError("Agent tree resource aggregation failed")
    return AgentTreeResources(
        input_tokens=int(usage_row["input_tokens"]),
        output_tokens=int(usage_row["output_tokens"]),
        cached_input_tokens=int(usage_row["cached_input_tokens"]),
        reasoning_output_tokens=int(usage_row["reasoning_output_tokens"]),
        total_tokens=int(usage_row["total_tokens"]),
        model_calls=int(usage_row["model_calls"]),
        elapsed_seconds=max(0, int(float(run_row["elapsed_seconds"]))),
        run_count=int(run_row["run_count"]),
        agent_count=int(tree_row["agent_count"]),
        active_agent_count=int(tree_row["active_agent_count"]),
        active_run_count=int(run_row["active_run_count"] or 0),
        pending_mailbox_count=int(tree_row["pending_mailbox_count"]),
    )


def agent_tree_budget_snapshot(
    connection: sqlite3.Connection,
    *,
    thread_id: str,
    now: str | None = None,
) -> AgentTreeBudgetSnapshot:
    root_id = root_thread_id(connection, thread_id)
    budget = get_agent_tree_budget(connection, root_id)
    resources = aggregate_agent_tree_resources(
        connection,
        root_thread_id=root_id,
        now=now,
    )
    return AgentTreeBudgetSnapshot(
        root_thread_id=root_id,
        budget=budget,
        resources=resources,
        exceeded_reasons=exceeded_reasons(budget, resources),
    )


__all__ = [
    "agent_tree_budget_snapshot",
    "aggregate_agent_tree_resources",
    "get_agent_tree_budget",
    "insert_agent_tree_budget",
]
