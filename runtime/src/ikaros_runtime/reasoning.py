"""Reasoning-effort vocabulary shared by configuration and Run inputs."""

from typing import Final

REASONING_EFFORT_ORDER: Final = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
    "ultra",
)
REASONING_EFFORT_LEVELS: Final = frozenset(REASONING_EFFORT_ORDER)

__all__ = ["REASONING_EFFORT_LEVELS", "REASONING_EFFORT_ORDER"]
