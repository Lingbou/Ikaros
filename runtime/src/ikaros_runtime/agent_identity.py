"""Structured agent-tree identity persisted with each spawned Thread."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .reasoning import REASONING_EFFORT_LEVELS


class AgentIdentity:
    """The spawning Run and immutable position of an Agent Thread in its tree."""

    __slots__ = ("parent_run_id", "parent_thread_id", "path", "depth", "role", "nickname")

    def __init__(
        self,
        parent_run_id: str,
        parent_thread_id: str,
        path: str,
        depth: int,
        role: str | None = None,
        nickname: str | None = None,
    ) -> None:
        if not isinstance(parent_run_id, str) or not parent_run_id:
            raise ValueError("agent parent run is invalid")
        if not isinstance(parent_thread_id, str) or not parent_thread_id:
            raise ValueError("agent parent thread is invalid")
        if not isinstance(path, str) or not path:
            raise ValueError("agent path is invalid")
        if isinstance(depth, bool) or not isinstance(depth, int) or depth < 1:
            raise ValueError("agent depth is invalid")
        for value in (role, nickname):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError("agent role and nickname must be non-empty strings")
        self.parent_run_id = parent_run_id
        self.parent_thread_id = parent_thread_id
        self.path = path
        self.depth = depth
        self.role = role
        self.nickname = nickname

    def __eq__(self, other: object) -> bool:
        return isinstance(other, AgentIdentity) and self.to_wire() == other.to_wire()

    def __hash__(self) -> int:
        return hash(
            (
                self.parent_run_id,
                self.parent_thread_id,
                self.path,
                self.depth,
                self.role,
                self.nickname,
            )
        )

    def __repr__(self) -> str:
        return f"AgentIdentity(path={self.path!r}, depth={self.depth})"

    def to_wire(self) -> dict[str, Any]:
        return {
            "parentRunId": self.parent_run_id,
            "parentThreadId": self.parent_thread_id,
            "path": self.path,
            "depth": self.depth,
            "role": self.role,
            "nickname": self.nickname,
        }

    @classmethod
    def from_wire(cls, value: object) -> AgentIdentity:
        if not isinstance(value, dict):
            raise ValueError("agent identity must be an object")
        if set(value) != {
            "parentRunId",
            "parentThreadId",
            "path",
            "depth",
            "role",
            "nickname",
        }:
            raise ValueError("agent identity fields are invalid")
        return cls(
            parent_run_id=str(value["parentRunId"]),
            parent_thread_id=str(value["parentThreadId"]),
            path=str(value["path"]),
            depth=value["depth"],  # type: ignore[arg-type]
            role=value["role"],  # type: ignore[arg-type]
            nickname=value["nickname"],  # type: ignore[arg-type]
        )


@dataclass(frozen=True, slots=True)
class AgentThreadSnapshot:
    """Persisted Agent identity joined with Thread and latest-Run state."""

    thread_id: str
    title: str | None
    parent_run_id: str
    parent_thread_id: str
    path: str
    depth: int
    role: str | None
    nickname: str | None
    archived_at: str | None
    latest_run_id: str | None
    latest_run_status: str
    provider_id: str | None
    model_id: str | None
    reasoning_effort: str | None
    created_at: str
    updated_at: str
    pending_mailbox_count: int

    def __post_init__(self) -> None:
        AgentIdentity(
            parent_run_id=self.parent_run_id,
            parent_thread_id=self.parent_thread_id,
            path=self.path,
            depth=self.depth,
            role=self.role,
            nickname=self.nickname,
        )
        for label, value in (
            ("Agent Thread ID", self.thread_id),
            ("Agent latest Run status", self.latest_run_status),
            ("Agent Thread creation time", self.created_at),
            ("Agent Thread update time", self.updated_at),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"{label} is invalid")
        if self.title is not None and (not isinstance(self.title, str) or not self.title):
            raise ValueError("Agent Thread title is invalid")
        if self.archived_at is not None and (
            not isinstance(self.archived_at, str) or not self.archived_at
        ):
            raise ValueError("Agent Thread archive time is invalid")
        if self.latest_run_id is not None and (
            not isinstance(self.latest_run_id, str) or not self.latest_run_id
        ):
            raise ValueError("Agent latest Run ID is invalid")
        if self.latest_run_status not in {
            "idle",
            "queued",
            "running",
            "completed",
            "failed",
            "cancelled",
        }:
            raise ValueError("Agent latest Run status is invalid")
        if (self.provider_id is None) != (self.model_id is None):
            raise ValueError("Agent latest execution profile is incomplete")
        for label, profile_value in (
            ("Agent provider ID", self.provider_id),
            ("Agent model ID", self.model_id),
        ):
            if profile_value is not None and (
                not isinstance(profile_value, str) or not profile_value
            ):
                raise ValueError(f"{label} is invalid")
        if self.reasoning_effort is not None and (
            self.model_id is None
            or self.reasoning_effort not in REASONING_EFFORT_LEVELS
        ):
            raise ValueError("Agent reasoning effort is invalid")
        if (
            isinstance(self.pending_mailbox_count, bool)
            or not isinstance(self.pending_mailbox_count, int)
            or self.pending_mailbox_count < 0
        ):
            raise ValueError("Agent pending mailbox count is invalid")

    @property
    def closed(self) -> bool:
        return self.archived_at is not None

    def to_wire(self) -> dict[str, Any]:
        return {
            "threadId": self.thread_id,
            "title": self.title,
            "parentRunId": self.parent_run_id,
            "parentThreadId": self.parent_thread_id,
            "taskName": self.path,
            "depth": self.depth,
            "role": self.role,
            "nickname": self.nickname,
            "archivedAt": self.archived_at,
            "latestRunId": self.latest_run_id,
            "status": self.latest_run_status,
            "providerId": self.provider_id,
            "modelId": self.model_id,
            "reasoningEffort": self.reasoning_effort,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
            "pendingMailboxCount": self.pending_mailbox_count,
        }


__all__ = ["AgentIdentity", "AgentThreadSnapshot"]
