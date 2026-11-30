"""Structured agent-tree identity, mirroring Codex's SessionSource::SubAgent."""

from __future__ import annotations

from typing import Any


class AgentIdentity:
    """Where an agent Thread sits in its tree: parent, path, depth, role, nickname."""

    __slots__ = ("parent_thread_id", "path", "depth", "role", "nickname")

    def __init__(
        self,
        parent_thread_id: str,
        path: str,
        depth: int,
        role: str | None = None,
        nickname: str | None = None,
    ) -> None:
        if not isinstance(parent_thread_id, str) or not parent_thread_id:
            raise ValueError("agent parent thread is invalid")
        if not isinstance(path, str) or not path:
            raise ValueError("agent path is invalid")
        if isinstance(depth, bool) or not isinstance(depth, int) or depth < 1:
            raise ValueError("agent depth is invalid")
        for value in (role, nickname):
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError("agent role and nickname must be non-empty strings")
        self.parent_thread_id = parent_thread_id
        self.path = path
        self.depth = depth
        self.role = role
        self.nickname = nickname

    def __eq__(self, other: object) -> bool:
        return isinstance(other, AgentIdentity) and self.to_wire() == other.to_wire()

    def __hash__(self) -> int:
        return hash((self.parent_thread_id, self.path, self.depth, self.role, self.nickname))

    def __repr__(self) -> str:
        return f"AgentIdentity(path={self.path!r}, depth={self.depth})"

    def to_wire(self) -> dict[str, Any]:
        return {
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
        if set(value) != {"parentThreadId", "path", "depth", "role", "nickname"}:
            raise ValueError("agent identity fields are invalid")
        return cls(
            parent_thread_id=str(value["parentThreadId"]),
            path=str(value["path"]),
            depth=value["depth"],  # type: ignore[arg-type]
            role=value["role"],  # type: ignore[arg-type]
            nickname=value["nickname"],  # type: ignore[arg-type]
        )


__all__ = ["AgentIdentity"]
