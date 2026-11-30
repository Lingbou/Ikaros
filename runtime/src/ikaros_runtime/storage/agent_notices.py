"""Persistence helpers for model-visible Agent completion notices."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from ..agent_notice import AgentNotice
from ..run_input import ContextItemRecord

_MAX_SQL_PARAMETERS = 500


def insert_agent_notice(connection: sqlite3.Connection, notice: AgentNotice) -> None:
    connection.execute(
        """
        INSERT INTO agent_notices(
            notice_id, seq, thread_id, after_turn_id, child_thread_id, child_run_id,
            child_title, task_name, status, summary, content, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            notice.id,
            notice.seq,
            notice.parent_thread_id,
            notice.after_turn_id,
            notice.child_thread_id,
            notice.child_run_id,
            notice.child_title,
            notice.task_name,
            notice.status,
            notice.summary,
            notice.content,
            notice.created_at,
        ),
    )


def agent_notice_from_row(row: sqlite3.Row) -> AgentNotice:
    return AgentNotice(
        seq=int(row["seq"]),
        parent_thread_id=str(row["thread_id"]),
        after_turn_id=str(row["after_turn_id"]),
        child_thread_id=str(row["child_thread_id"]),
        child_run_id=str(row["child_run_id"]),
        child_title=str(row["child_title"]),
        task_name=str(row["task_name"]),
        status=str(row["status"]),
        summary=str(row["summary"]),
        content=str(row["content"]),
        created_at=str(row["created_at"]),
    )


def agent_notice_context_record(notice: AgentNotice) -> ContextItemRecord:
    return ContextItemRecord(
        item_id=notice.id,
        turn_id=notice.after_turn_id,
        run_id=f"notice_run_{notice.seq}",
        kind="agent_notice",
        role="user",
        content=notice.content,
        data={
            **notice.to_wire(),
            "noticeId": notice.id,
        },
    )


def agent_notice_context_records_for_turns(
    connection: sqlite3.Connection,
    turn_ids: Sequence[str],
) -> dict[str, tuple[ContextItemRecord, ...]]:
    grouped: dict[str, list[ContextItemRecord]] = {}
    for notice in _notices_for_turns(connection, turn_ids):
        grouped.setdefault(notice.after_turn_id, []).append(
            agent_notice_context_record(notice)
        )
    return {turn_id: tuple(records) for turn_id, records in grouped.items()}


def agent_notice_context_records_by_id(
    connection: sqlite3.Connection,
    notice_ids: Sequence[str],
) -> dict[str, ContextItemRecord]:
    if not notice_ids:
        return {}
    result: dict[str, ContextItemRecord] = {}
    for offset in range(0, len(notice_ids), _MAX_SQL_PARAMETERS):
        batch = tuple(notice_ids[offset : offset + _MAX_SQL_PARAMETERS])
        placeholders = ",".join("?" for _ in batch)
        rows = connection.execute(
            f"SELECT * FROM agent_notices WHERE notice_id IN ({placeholders})",
            batch,
        ).fetchall()
        for row in rows:
            notice = agent_notice_from_row(row)
            result[notice.id] = agent_notice_context_record(notice)
    return result


def agent_notices_for_turns(
    connection: sqlite3.Connection,
    turn_ids: Sequence[str],
) -> dict[str, tuple[AgentNotice, ...]]:
    grouped: dict[str, list[AgentNotice]] = {}
    for notice in _notices_for_turns(connection, turn_ids):
        grouped.setdefault(notice.after_turn_id, []).append(notice)
    return {turn_id: tuple(notices) for turn_id, notices in grouped.items()}


def _notices_for_turns(
    connection: sqlite3.Connection,
    turn_ids: Sequence[str],
) -> tuple[AgentNotice, ...]:
    if not turn_ids:
        return ()
    notices: list[AgentNotice] = []
    for offset in range(0, len(turn_ids), _MAX_SQL_PARAMETERS):
        batch = tuple(turn_ids[offset : offset + _MAX_SQL_PARAMETERS])
        placeholders = ",".join("?" for _ in batch)
        rows = connection.execute(
            f"""
            SELECT seq, thread_id, after_turn_id, child_thread_id, child_run_id,
                   child_title, task_name, status, summary, content, created_at
            FROM agent_notices
            WHERE after_turn_id IN ({placeholders})
            ORDER BY seq ASC
            """,
            batch,
        ).fetchall()
        notices.extend(agent_notice_from_row(row) for row in rows)
    notices.sort(key=lambda notice: notice.seq)
    return tuple(notices)


__all__ = [
    "agent_notice_context_record",
    "agent_notice_context_records_by_id",
    "agent_notice_context_records_for_turns",
    "agent_notice_from_row",
    "agent_notices_for_turns",
    "insert_agent_notice",
]
