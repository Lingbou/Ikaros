from __future__ import annotations

from pathlib import Path

import pytest

from ikaros_runtime.agent_identity import AgentIdentity
from ikaros_runtime.errors import InvalidParamsError
from ikaros_runtime.services.threads import ThreadService
from ikaros_runtime.storage import SqliteRuntimeStore

from .helpers import prepare_turn


def _create_agent_thread(
    store: SqliteRuntimeStore,
    *,
    parent_thread_id: str,
    parent_run_id: str,
    title: str,
    path: str,
    depth: int,
):
    return store.create_thread_once(
        title,
        client_request_id=f"create:{path}",
        origin="agent",
        agent=AgentIdentity(
            parent_run_id=parent_run_id,
            parent_thread_id=parent_thread_id,
            path=path,
            depth=depth,
            role="worker",
            nickname=title,
        ),
    )[0]


def test_agent_tree_resolves_root_includes_closed_agents_and_profiles(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    service = ThreadService(store, lambda _value: None)
    try:
        root, _root_event = store.create_thread("Root")
        root_turn = prepare_turn(
            store,
            thread_id=root.id,
            branch_id=root.default_branch_id,
            content="root task",
            provider_id="scripted",
            model_id="scripted-v1",
            reasoning_effort="medium",
        )

        child = _create_agent_thread(
            store,
            parent_thread_id=root.id,
            parent_run_id=root_turn.run_id,
            title="Research",
            path="root/research",
            depth=1,
        )
        child_turn = prepare_turn(
            store,
            thread_id=child.id,
            branch_id=child.default_branch_id,
            content="research task",
            provider_id="scripted",
            model_id="scripted-v2",
            reasoning_effort="high",
        )

        grandchild = store.create_thread_once(
            "Deep research",
            client_request_id="create:root/research/deep",
            origin="agent",
            agent=AgentIdentity(
                parent_run_id=child_turn.run_id,
                parent_thread_id=child.id,
                path="root/research/deep",
                depth=2,
                role="worker",
                nickname="Deep research",
            ),
        )[0]
        prepare_turn(
            store,
            thread_id=grandchild.id,
            branch_id=grandchild.default_branch_id,
            content="deep task",
            provider_id="scripted",
            model_id="scripted-v1",
            reasoning_effort="low",
        )

        sibling = _create_agent_thread(
            store,
            parent_thread_id=root.id,
            parent_run_id=root_turn.run_id,
            title="Writer",
            path="root/writer",
            depth=1,
        )
        store.terminalize_run(child_turn.run_id, "completed")
        service.archive({"threadId": child.id})
        store.queue_agent_message(
            target_thread_id=sibling.id,
            source_thread_id=root.id,
            source_task_name="root",
            content="queued for writer",
            client_request_id="tree-mailbox-message",
        )

        from_root = service.agent_tree({"threadId": root.id})
        from_closed_child = service.agent_tree({"threadId": child.id})
        from_grandchild = service.agent_tree({"threadId": grandchild.id})

        assert from_root == from_closed_child == from_grandchild
        assert from_root["rootThreadId"] == root.id
        assert from_root["rootThread"]["id"] == root.id
        assert from_root["budget"] == {
            "maxTotalTokens": None,
            "maxModelCalls": None,
            "maxWallSeconds": None,
            "maxActiveAgents": None,
        }
        assert from_root["resources"]["runCount"] == 3
        assert from_root["resources"]["agentCount"] == 3
        assert from_root["resources"]["pendingMailboxCount"] == 1
        assert from_root["exceededReasons"] == []
        agents = from_root["agents"]
        assert [agent["threadId"] for agent in agents] == [
            child.id,
            grandchild.id,
            sibling.id,
        ]
        by_id = {agent["threadId"]: agent for agent in agents}
        assert by_id[child.id]["archivedAt"] is not None
        assert by_id[child.id]["parentThreadId"] == root.id
        assert by_id[child.id]["providerId"] == "scripted"
        assert by_id[child.id]["modelId"] == "scripted-v2"
        assert by_id[child.id]["reasoningEffort"] == "high"
        assert by_id[grandchild.id]["parentThreadId"] == child.id
        assert by_id[grandchild.id]["depth"] == 2
        assert by_id[grandchild.id]["reasoningEffort"] == "low"
        assert by_id[sibling.id]["archivedAt"] is None
        assert by_id[sibling.id]["pendingMailboxCount"] == 1
    finally:
        store.close()


def test_agent_tree_rejects_missing_and_invalid_parameters(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    service = ThreadService(store, lambda _value: None)
    try:
        with pytest.raises(InvalidParamsError, match="thread tree root was not found"):
            service.agent_tree({"threadId": "thread_missing"})
        with pytest.raises(InvalidParamsError, match="exactly one threadId"):
            service.agent_tree({})
        with pytest.raises(InvalidParamsError, match="exactly one threadId"):
            service.agent_tree({"threadId": "thread_x", "extra": True})
    finally:
        store.close()
