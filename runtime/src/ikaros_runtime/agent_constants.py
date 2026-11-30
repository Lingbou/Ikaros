"""Stable Agent tool bounds shared by the Runtime service and tool contracts."""

from typing import Final

DEFAULT_WAIT_AGENT_TIMEOUT_MS: Final = 30_000
MAX_WAIT_AGENT_TIMEOUT_MS: Final = 300_000
AGENT_TASK_NAME_MAX_CHARS: Final = 200

__all__ = [
    "AGENT_TASK_NAME_MAX_CHARS",
    "DEFAULT_WAIT_AGENT_TIMEOUT_MS",
    "MAX_WAIT_AGENT_TIMEOUT_MS",
]
