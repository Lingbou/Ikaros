"""Port-level tests for the Agent control plane."""

from __future__ import annotations

from typing import Any

import pytest

from ikaros_runtime.agent_control import AgentControlError, AgentRegistry
from ikaros_runtime.agent_control.ports import AgentGraphPort
from ikaros_runtime.agent_identity import AgentIdentity, AgentThreadSnapshot


def _snapshot(
    thread_id: str,
    *,
    path: str,
    nickname: str | None = None,
    closed: bool = False,
) -> AgentThreadSnapshot:
    return AgentThreadSnapshot(
        thread_id=thread_id,
        title=nickname or path.rsplit("/", 1)[-1],
        parent_run_id="run_root",
        parent_thread_id="thread_root",
        path=path,
        depth=1,
        role="worker",
        nickname=nickname,
        archived_at="2026-01-01T00:00:00.000Z" if closed else None,
        latest_run_id=None,
        latest_run_status="completed",
        provider_id=None,
        model_id=None,
        reasoning_effort=None,
        created_at="2026-01-01T00:00:00.000Z",
        updated_at="2026-01-01T00:00:00.000Z",
        pending_mailbox_count=0,
    )


class _FakeGraphPort:
    def __init__(self, records: tuple[AgentThreadSnapshot, ...]) -> None:
        self._records = {record.thread_id: record for record in records}

    def agent_thread(self, thread_id: str) -> AgentThreadSnapshot | None:
        return self._records.get(thread_id)

    def agent_thread_id_for_client_request_id(self, client_request_id: str) -> str | None:
        del client_request_id
        return None

    def agent_root_thread_id(self, thread_id: str) -> str:
        del thread_id
        return "thread_root"

    def agent_threads_in_root(
        self, *, root_thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]:
        assert root_thread_id == "thread_root"
        return tuple(
            record
            for record in self._records.values()
            if include_closed or not record.closed
        )

    def agent_subtree(
        self, *, thread_id: str, include_closed: bool
    ) -> tuple[AgentThreadSnapshot, ...]:
        del thread_id, include_closed
        return tuple(self._records.values())

    def agent_identity(self, thread_id: str) -> AgentIdentity | None:
        del thread_id
        return None

    def active_agent_child_count(self, parent_run_id: str) -> int:
        del parent_run_id
        return 0

    def unique_agent_path(self, path: str) -> str:
        return path

    def create_thread_once(
        self,
        title: str | None,
        client_request_id: str,
        *,
        workspace: Any = None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> Any:
        del title, client_request_id, workspace, origin, agent
        raise AssertionError("not used")


def test_agent_registry_resolves_and_lists_from_graph_port_only() -> None:
    graph: AgentGraphPort = _FakeGraphPort(
        (
            _snapshot("thread_researcher", path="root/research", nickname="Researcher"),
            _snapshot("thread_closed", path="root/closed", nickname="Closed", closed=True),
        )
    )
    registry = AgentRegistry(graph)

    assert registry.resolve(
        caller_thread_id="thread_root",
        target="researcher",
    ).thread_id == "thread_researcher"
    assert [
        record.thread_id
        for record in registry.list_live(
            caller_thread_id="thread_root",
            path_prefix="research",
        )
    ] == ["thread_researcher"]
    assert registry.get("thread_closed") is not None
    with pytest.raises(AgentControlError) as raised:
        registry.resolve(caller_thread_id="thread_root", target="Closed")
    assert raised.value.code == "agent_closed"
    assert len(registry.subtree("thread_root")) == 2
