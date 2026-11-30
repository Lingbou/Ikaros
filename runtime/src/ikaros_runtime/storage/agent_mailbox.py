"""Durable queue-only messages waiting for an Agent follow-up."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any

from ..domain import PreparedTurn
from ..json_codec import loads as json_loads


@dataclass(frozen=True, slots=True)
class AgentMailboxMessage:
    message_id: str
    seq: int
    target_thread_id: str
    source_thread_id: str
    source_task_name: str
    content: str
    client_request_id: str
    status: str
    created_at: str
    consumed_at: str | None
    consumed_run_id: str | None
    consumed_event_seq: int | None
    consumed_by_followup_request_id: str | None

    def __post_init__(self) -> None:
        for label, value in (
            ("mailbox message ID", self.message_id),
            ("mailbox target Thread ID", self.target_thread_id),
            ("mailbox source Thread ID", self.source_thread_id),
            ("mailbox source task name", self.source_task_name),
            ("mailbox content", self.content),
            ("mailbox client request ID", self.client_request_id),
            ("mailbox creation time", self.created_at),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label} is invalid")
        if isinstance(self.seq, bool) or not isinstance(self.seq, int) or self.seq < 1:
            raise ValueError("mailbox event sequence is invalid")
        if self.status not in {"pending", "consumed"}:
            raise ValueError("mailbox status is invalid")
        consumed_values = (
            self.consumed_at,
            self.consumed_run_id,
            self.consumed_event_seq,
            self.consumed_by_followup_request_id,
        )
        if self.status == "pending" and any(value is not None for value in consumed_values):
            raise ValueError("pending mailbox message has consumption metadata")
        if self.status == "consumed" and (
            any(value is None for value in consumed_values)
            or self.consumed_event_seq is None
            or isinstance(self.consumed_event_seq, bool)
            or self.consumed_event_seq < 1
        ):
            raise ValueError("consumed mailbox message is missing consumption metadata")

    def to_wire(self) -> dict[str, Any]:
        return {
            "messageId": self.message_id,
            "seq": self.seq,
            "targetThreadId": self.target_thread_id,
            "sourceThreadId": self.source_thread_id,
            "sourceTaskName": self.source_task_name,
            "content": self.content,
            "clientRequestId": self.client_request_id,
            "status": self.status,
            "createdAt": self.created_at,
            "consumedAt": self.consumed_at,
            "consumedRunId": self.consumed_run_id,
            "consumedEventSeq": self.consumed_event_seq,
            "consumedByFollowupRequestId": self.consumed_by_followup_request_id,
        }


def insert_agent_mailbox_message(
    connection: sqlite3.Connection,
    message: AgentMailboxMessage,
) -> None:
    connection.execute(
        """
        INSERT INTO agent_mailbox(
            message_id, seq, target_thread_id, source_thread_id, source_task_name,
            content, client_request_id, status, created_at, consumed_at,
            consumed_run_id, consumed_event_seq, consumed_by_followup_request_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            message.message_id,
            message.seq,
            message.target_thread_id,
            message.source_thread_id,
            message.source_task_name,
            message.content,
            message.client_request_id,
            message.status,
            message.created_at,
            message.consumed_at,
            message.consumed_run_id,
            message.consumed_event_seq,
            message.consumed_by_followup_request_id,
        ),
    )


def agent_mailbox_message_from_row(row: sqlite3.Row) -> AgentMailboxMessage:
    return AgentMailboxMessage(
        message_id=str(row["message_id"]),
        seq=int(row["seq"]),
        target_thread_id=str(row["target_thread_id"]),
        source_thread_id=str(row["source_thread_id"]),
        source_task_name=str(row["source_task_name"]),
        content=str(row["content"]),
        client_request_id=str(row["client_request_id"]),
        status=str(row["status"]),
        created_at=str(row["created_at"]),
        consumed_at=str(row["consumed_at"]) if row["consumed_at"] is not None else None,
        consumed_run_id=(
            str(row["consumed_run_id"]) if row["consumed_run_id"] is not None else None
        ),
        consumed_event_seq=(
            int(row["consumed_event_seq"])
            if row["consumed_event_seq"] is not None
            else None
        ),
        consumed_by_followup_request_id=(
            str(row["consumed_by_followup_request_id"])
            if row["consumed_by_followup_request_id"] is not None
            else None
        ),
    )


def agent_mailbox_message_by_client_request_id(
    connection: sqlite3.Connection,
    client_request_id: str,
) -> AgentMailboxMessage | None:
    row = connection.execute(
        "SELECT * FROM agent_mailbox WHERE client_request_id = ?",
        (client_request_id,),
    ).fetchone()
    return agent_mailbox_message_from_row(row) if row is not None else None


def pending_agent_mailbox_messages(
    connection: sqlite3.Connection,
    target_thread_id: str,
) -> tuple[AgentMailboxMessage, ...]:
    rows = connection.execute(
        """
        SELECT * FROM agent_mailbox
        WHERE target_thread_id = ? AND status = 'pending'
        ORDER BY seq ASC
        """,
        (target_thread_id,),
    ).fetchall()
    return tuple(agent_mailbox_message_from_row(row) for row in rows)


def pending_agent_mailbox_count(
    connection: sqlite3.Connection,
    target_thread_id: str,
) -> int:
    row = connection.execute(
        """
        SELECT COUNT(*) FROM agent_mailbox
        WHERE target_thread_id = ? AND status = 'pending'
        """,
        (target_thread_id,),
    ).fetchone()
    return int(row[0]) if row is not None else 0


def find_turn_request(
    connection: sqlite3.Connection,
    client_request_id: str,
) -> tuple[PreparedTurn, dict[str, Any]] | None:
    """Read a Run request by client identity without re-validating config."""

    row = connection.execute(
        """
        SELECT r.id AS run_id, r.turn_id, t.thread_id, t.branch_id, i.data_json
        FROM runs r
        JOIN turns t ON t.id = r.turn_id
        JOIN items i ON i.run_id = r.id AND i.ordinal = 1
        WHERE r.client_request_id = ?
        """,
        (client_request_id,),
    ).fetchone()
    if row is None:
        return None
    data = json_loads(str(row["data_json"]))
    if not isinstance(data, dict):
        raise RuntimeError("Run submission Item data is invalid")
    return (
        PreparedTurn(
            turn_id=str(row["turn_id"]),
            run_id=str(row["run_id"]),
            thread_id=str(row["thread_id"]),
            branch_id=str(row["branch_id"]),
            initial_events=(),
            newly_created=False,
        ),
        data,
    )


__all__ = [
    "AgentMailboxMessage",
    "agent_mailbox_message_by_client_request_id",
    "agent_mailbox_message_from_row",
    "find_turn_request",
    "insert_agent_mailbox_message",
    "pending_agent_mailbox_count",
    "pending_agent_mailbox_messages",
]
