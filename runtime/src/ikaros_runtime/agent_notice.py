"""Model-visible completion notices emitted when a spawned Agent settles."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Final

from .domain import JournalEvent, JsonObject

AGENT_NOTICE_STATUSES: Final = frozenset({"completed", "failed", "cancelled"})
AGENT_NOTICE_TYPE: Final = "agent.notice"
AGENT_NOTICE_TAG: Final = "subagent_notification"

_EVENT_PAYLOAD_KEYS = {
    "childThreadId",
    "childRunId",
    "childTitle",
    "taskName",
    "status",
    "summary",
    "content",
    "turnId",
}


def render_agent_notice_content(
    *,
    task_name: str,
    child_thread_id: str,
    child_title: str,
    status: str,
    summary: str,
) -> str:
    """Render a Codex-style contextual notification that cannot close its wrapper."""

    body = json.dumps(
        {
            "agent_path": task_name,
            "agent_thread_id": child_thread_id,
            "title": child_title,
            "status": status,
            "summary": summary,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<{AGENT_NOTICE_TAG}>\n{body}\n</{AGENT_NOTICE_TAG}>"


@dataclass(frozen=True, slots=True)
class AgentNotice:
    """A projected child-completion fact attached after one parent Turn."""

    seq: int
    parent_thread_id: str
    after_turn_id: str
    child_thread_id: str
    child_run_id: str
    child_title: str
    task_name: str
    status: str
    summary: str
    content: str
    created_at: str

    def __post_init__(self) -> None:
        if isinstance(self.seq, bool) or not isinstance(self.seq, int) or self.seq < 1:
            raise ValueError("Agent notice sequence is invalid")
        for label, value in (
            ("Agent notice parent Thread", self.parent_thread_id),
            ("Agent notice Turn", self.after_turn_id),
            ("Agent notice child Thread", self.child_thread_id),
            ("Agent notice child Run", self.child_run_id),
            ("Agent notice child title", self.child_title),
            ("Agent notice task name", self.task_name),
            ("Agent notice created time", self.created_at),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{label} is invalid")
        if self.status not in AGENT_NOTICE_STATUSES:
            raise ValueError("Agent notice status is invalid")
        if not isinstance(self.summary, str) or not isinstance(self.content, str):
            raise ValueError("Agent notice body is invalid")
        expected = render_agent_notice_content(
            task_name=self.task_name,
            child_thread_id=self.child_thread_id,
            child_title=self.child_title,
            status=self.status,
            summary=self.summary,
        )
        if self.content != expected:
            raise ValueError("Agent notice content is not canonical")

    @property
    def id(self) -> str:
        return f"notice_{self.seq}"

    def to_wire(self) -> JsonObject:
        return {
            "id": self.id,
            "seq": self.seq,
            "threadId": self.parent_thread_id,
            "turnId": self.after_turn_id,
            "childThreadId": self.child_thread_id,
            "childRunId": self.child_run_id,
            "childTitle": self.child_title,
            "taskName": self.task_name,
            "status": self.status,
            "summary": self.summary,
            "createdAt": self.created_at,
        }

    @classmethod
    def from_event(cls, event: JournalEvent) -> AgentNotice:
        if event.type != AGENT_NOTICE_TYPE:
            raise ValueError("event is not an Agent notice")
        if set(event.payload) != _EVENT_PAYLOAD_KEYS:
            raise ValueError("Agent notice payload fields are invalid")
        if (
            event.thread_id is None
            or event.branch_id is None
            or event.turn_id is None
            or event.run_id is not None
            or event.item_id is not None
        ):
            raise ValueError("Agent notice event scope is invalid")
        if event.payload["turnId"] != event.turn_id:
            raise ValueError("Agent notice Turn scope is invalid")
        values = {
            key: event.payload[key]
            for key in (
                "childThreadId",
                "childRunId",
                "childTitle",
                "taskName",
                "status",
                "summary",
                "content",
            )
        }
        if any(not isinstance(value, str) for value in values.values()):
            raise ValueError("Agent notice payload values are invalid")
        return cls(
            seq=event.seq,
            parent_thread_id=event.thread_id,
            after_turn_id=event.turn_id,
            child_thread_id=values["childThreadId"],
            child_run_id=values["childRunId"],
            child_title=values["childTitle"],
            task_name=values["taskName"],
            status=values["status"],
            summary=values["summary"],
            content=values["content"],
            created_at=event.timestamp,
        )


__all__ = [
    "AGENT_NOTICE_STATUSES",
    "AGENT_NOTICE_TAG",
    "AGENT_NOTICE_TYPE",
    "AgentNotice",
    "render_agent_notice_content",
]
