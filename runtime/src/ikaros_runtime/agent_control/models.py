"""Shared Agent control-plane errors."""

from __future__ import annotations


class AgentControlError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


__all__ = ["AgentControlError"]
