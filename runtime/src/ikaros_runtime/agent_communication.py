"""Model-visible messages exchanged between Agent Threads."""

from __future__ import annotations

import json
from typing import Final, Literal

AGENT_MESSAGE_TAG: Final = "agent_message"
AgentMessageKind = Literal["message", "task"]


def render_agent_message_content(
    *,
    kind: AgentMessageKind,
    source_thread_id: str,
    source_task_name: str,
    message: str,
) -> str:
    """Render one attributed Agent message that cannot close its wrapper."""

    if kind not in {"message", "task"}:
        raise ValueError("Agent message kind is invalid")
    for label, value in (
        ("Agent message source Thread", source_thread_id),
        ("Agent message source task name", source_task_name),
        ("Agent message body", message),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} is invalid")
    body = json.dumps(
        {
            "kind": kind,
            "sourceThreadId": source_thread_id,
            "sourceTaskName": source_task_name,
            "message": message,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<{AGENT_MESSAGE_TAG}>\n{body}\n</{AGENT_MESSAGE_TAG}>"


__all__ = [
    "AGENT_MESSAGE_TAG",
    "AgentMessageKind",
    "render_agent_message_content",
]
