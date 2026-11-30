"""Narrow persistence and lifecycle ports used by the Agent control plane."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from ..agent_identity import AgentIdentity, AgentThreadSnapshot
from ..attachments import AttachmentRef
from ..domain import (
    JournalEvent,
    JsonObject,
    PreparedTurn,
    RunDescriptor,
    ThreadSummary,
    WorkspaceSummary,
)
from ..run_input import RunConfig, RunConfigTemplate
from ..storage.agent_mailbox import AgentMailboxMessage
from ..storage.thread_history import ThreadMetadata


class AgentGraphPort(Protocol):
    def agent_thread(self, thread_id: str) -> AgentThreadSnapshot | None: ...
    def agent_thread_id_for_client_request_id(self, client_request_id: str) -> str | None: ...
    def agent_root_thread_id(self, thread_id: str) -> str: ...
    def agent_threads_in_root(
        self, *, root_thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]: ...
    def agent_subtree(
        self, *, thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]: ...
    def agent_identity(self, thread_id: str) -> AgentIdentity | None: ...
    def active_agent_child_count(self, parent_run_id: str) -> int: ...
    def unique_agent_path(self, path: str) -> str: ...
    def create_thread_once(
        self,
        title: str | None,
        client_request_id: str,
        *,
        workspace: WorkspaceSummary | None = None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> tuple[ThreadSummary, JournalEvent, bool]: ...


class AgentRunPort(Protocol):
    def get_run(self, run_id: str) -> RunDescriptor: ...
    def get_run_config(self, run_id: str) -> RunConfig: ...
    def prepare_turn(
        self,
        *,
        thread_id: str,
        content: str,
        run_config_template: RunConfigTemplate,
        client_request_id: str | None = None,
        user_item_data: dict[str, Any] | None = None,
        attachments: Sequence[AttachmentRef] = (),
        agent_mailbox_message_ids: Sequence[str] = (),
    ) -> PreparedTurn: ...
    def run_status(self, run_id: str) -> str: ...
    def final_assistant_message_for_run(self, run_id: str) -> str | None: ...
    def thread_has_active_run(self, thread_id: str) -> bool: ...
    def find_turn_request_by_client_request_id(
        self, client_request_id: str
    ) -> tuple[PreparedTurn, dict[str, Any]] | None: ...
    def find_steer_item_by_client_request_id(
        self, request_id: str
    ) -> tuple[JsonObject, str] | None: ...
    def record_agent_notice(
        self, child_run_id: str, status: str, *, parent_run_id: str | None = None
    ) -> JournalEvent | None: ...
    def agent_parent_run_id_for_child_run(self, child_run_id: str) -> str | None: ...


class AgentMailboxPort(Protocol):
    def agent_mailbox_message_by_client_request_id(
        self, client_request_id: str
    ) -> AgentMailboxMessage | None: ...
    def queue_agent_message(
        self,
        *,
        target_thread_id: str,
        source_thread_id: str,
        source_task_name: str,
        content: str,
        client_request_id: str,
    ) -> tuple[AgentMailboxMessage, JournalEvent | None, int]: ...
    def pending_agent_mailbox_messages(
        self, target_thread_id: str
    ) -> tuple[AgentMailboxMessage, ...]: ...


class AgentTreeBudgetPort(Protocol):
    def assert_agent_tree_budget(
        self, run_id: str, *, phase: str, after_usage: bool = False
    ) -> None: ...


class AgentThreadReadPort(Protocol):
    def read_thread_slice(
        self,
        *,
        thread_id: str,
        item_id: str | None = None,
        before: int = 10,
        after: int = 10,
        max_chars: int = 24000,
    ) -> JsonObject: ...
    def get_thread(self, thread_id: str) -> ThreadMetadata: ...


@dataclass(frozen=True, slots=True)
class AgentControlPorts:
    """All persistence boundaries required by the local Agent control plane."""

    graph: AgentGraphPort
    runs: AgentRunPort
    mailbox: AgentMailboxPort
    budget: AgentTreeBudgetPort
    threads: AgentThreadReadPort


__all__ = [
    "AgentControlPorts",
    "AgentGraphPort",
    "AgentMailboxPort",
    "AgentRunPort",
    "AgentThreadReadPort",
    "AgentTreeBudgetPort",
]
