"""SQLite adapters for the Agent control-plane ports."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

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
from ..storage.store import SqliteRuntimeStore
from ..storage.thread_history import ThreadMetadata
from .ports import AgentControlPorts


class _SqliteAgentGraphPort:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def agent_thread(self, thread_id: str) -> AgentThreadSnapshot | None:
        return self._store.agent_thread(thread_id)

    def agent_thread_id_for_client_request_id(self, client_request_id: str) -> str | None:
        return self._store.agent_thread_id_for_client_request_id(client_request_id)

    def agent_root_thread_id(self, thread_id: str) -> str:
        return self._store.agent_root_thread_id(thread_id)

    def agent_threads_in_root(
        self, *, root_thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]:
        return self._store.agent_threads_in_root(
            root_thread_id=root_thread_id, include_closed=include_closed
        )

    def agent_subtree(
        self, *, thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]:
        return self._store.agent_subtree(thread_id=thread_id, include_closed=include_closed)

    def agent_identity(self, thread_id: str) -> AgentIdentity | None:
        return self._store.agent_identity(thread_id)

    def active_agent_child_count(self, parent_run_id: str) -> int:
        return self._store.active_agent_child_count(parent_run_id)

    def unique_agent_path(self, path: str) -> str:
        return self._store.unique_agent_path(path)

    def create_thread_once(
        self,
        title: str | None,
        client_request_id: str,
        *,
        workspace: WorkspaceSummary | None = None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> tuple[ThreadSummary, JournalEvent, bool]:
        return self._store.create_thread_once(
            title,
            client_request_id,
            workspace=workspace,
            origin=origin,
            agent=agent,
        )


class _SqliteAgentRunPort:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def get_run(self, run_id: str) -> RunDescriptor:
        return self._store.get_run(run_id)

    def get_run_config(self, run_id: str) -> RunConfig:
        return self._store.get_run_config(run_id)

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
    ) -> PreparedTurn:
        return self._store.prepare_turn(
            thread_id=thread_id,
            content=content,
            run_config_template=run_config_template,
            client_request_id=client_request_id,
            user_item_data=user_item_data,
            attachments=attachments,
            agent_mailbox_message_ids=agent_mailbox_message_ids,
        )

    def run_status(self, run_id: str) -> str:
        return self._store.run_status(run_id)

    def final_assistant_message_for_run(self, run_id: str) -> str | None:
        return self._store.final_assistant_message_for_run(run_id)

    def thread_has_active_run(self, thread_id: str) -> bool:
        return self._store.thread_has_active_run(thread_id)

    def find_turn_request_by_client_request_id(
        self, client_request_id: str
    ) -> tuple[PreparedTurn, dict[str, Any]] | None:
        return self._store.find_turn_request_by_client_request_id(client_request_id)

    def find_steer_item_by_client_request_id(
        self, request_id: str
    ) -> tuple[JsonObject, str] | None:
        return self._store.find_steer_item_by_client_request_id(request_id)

    def record_agent_notice(
        self, child_run_id: str, status: str, *, parent_run_id: str | None = None
    ) -> JournalEvent | None:
        return self._store.record_agent_notice(
            child_run_id, status, parent_run_id=parent_run_id
        )

    def agent_parent_run_id_for_child_run(self, child_run_id: str) -> str | None:
        return self._store.agent_parent_run_id_for_child_run(child_run_id)


class _SqliteAgentMailboxPort:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def agent_mailbox_message_by_client_request_id(
        self, client_request_id: str
    ) -> AgentMailboxMessage | None:
        return self._store.agent_mailbox_message_by_client_request_id(client_request_id)

    def queue_agent_message(
        self,
        *,
        target_thread_id: str,
        source_thread_id: str,
        source_task_name: str,
        content: str,
        client_request_id: str,
    ) -> tuple[AgentMailboxMessage, JournalEvent | None, int]:
        return self._store.queue_agent_message(
            target_thread_id=target_thread_id,
            source_thread_id=source_thread_id,
            source_task_name=source_task_name,
            content=content,
            client_request_id=client_request_id,
        )

    def pending_agent_mailbox_messages(
        self, target_thread_id: str
    ) -> tuple[AgentMailboxMessage, ...]:
        return self._store.pending_agent_mailbox_messages(target_thread_id)


class _SqliteAgentTreeBudgetPort:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def assert_agent_tree_budget(
        self, run_id: str, *, phase: str, after_usage: bool = False
    ) -> None:
        self._store.assert_agent_tree_budget(run_id, phase=phase, after_usage=after_usage)


class _SqliteAgentThreadReadPort:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def read_thread_slice(
        self,
        *,
        thread_id: str,
        item_id: str | None = None,
        before: int = 10,
        after: int = 10,
        max_chars: int = 24000,
    ) -> JsonObject:
        return self._store.read_thread_slice(
            thread_id=thread_id,
            item_id=item_id,
            before=before,
            after=after,
            max_chars=max_chars,
        )

    def get_thread(self, thread_id: str) -> ThreadMetadata:
        return self._store.get_thread(thread_id)


def sqlite_agent_control_ports(store: SqliteRuntimeStore) -> AgentControlPorts:
    """Wrap one SQLite store in the narrow ports consumed by control services."""

    return AgentControlPorts(
        graph=_SqliteAgentGraphPort(store),
        runs=_SqliteAgentRunPort(store),
        mailbox=_SqliteAgentMailboxPort(store),
        budget=_SqliteAgentTreeBudgetPort(store),
        threads=_SqliteAgentThreadReadPort(store),
    )


__all__ = ["sqlite_agent_control_ports"]
