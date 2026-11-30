from __future__ import annotations

from pathlib import Path

import pytest

from ikaros_runtime.agent_budget import (
    AGENT_TREE_MAX_ACTIVE_AGENTS_ENV,
    AGENT_TREE_MAX_MODEL_CALLS_ENV,
    AGENT_TREE_MAX_TOKENS_ENV,
    AGENT_TREE_MAX_WALL_SECONDS_ENV,
    AgentTreeBudget,
)
from ikaros_runtime.agent_identity import AgentIdentity
from ikaros_runtime.domain import ModelUsage
from ikaros_runtime.errors import AgentTreeBudgetExceededError
from ikaros_runtime.storage import SqliteRuntimeStore

from .helpers import prepare_turn


def _complete_model_call(
    store: SqliteRuntimeStore,
    *,
    run_id: str,
    usage: ModelUsage,
) -> None:
    store.mark_run_running(run_id)
    store.prepare_model_step(run_id, step_ordinal=1)
    store.complete_provider_step(
        run_id,
        step_ordinal=1,
        assistant_item_id=None,
        tool_calls=(),
        reasoning_content=None,
        usage=usage,
        response_model_id="scripted-v1",
        request_id=f"request-{run_id}",
    )


def test_agent_tree_budget_environment_and_root_thread_freeze(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    budget = AgentTreeBudget.from_environment(
        {
            AGENT_TREE_MAX_TOKENS_ENV: "5000",
            AGENT_TREE_MAX_MODEL_CALLS_ENV: "7",
            AGENT_TREE_MAX_WALL_SECONDS_ENV: "120",
            AGENT_TREE_MAX_ACTIVE_AGENTS_ENV: "0",
        }
    )
    assert budget == AgentTreeBudget(5000, 7, 120, None)
    with pytest.raises(ValueError, match=AGENT_TREE_MAX_MODEL_CALLS_ENV):
        AgentTreeBudget.from_environment({AGENT_TREE_MAX_MODEL_CALLS_ENV: "-1"})

    monkeypatch.setenv(AGENT_TREE_MAX_TOKENS_ENV, "5000")
    monkeypatch.setenv(AGENT_TREE_MAX_MODEL_CALLS_ENV, "7")
    monkeypatch.setenv(AGENT_TREE_MAX_WALL_SECONDS_ENV, "120")
    monkeypatch.setenv(AGENT_TREE_MAX_ACTIVE_AGENTS_ENV, "2")
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        root, created = store.create_thread("Budget root")
        assert created.payload["agentTreeBudget"] == {
            "maxTotalTokens": 5000,
            "maxModelCalls": 7,
            "maxWallSeconds": 120,
            "maxActiveAgents": 2,
        }
        child = store.create_thread_once(
            "Budget child",
            "budget-child",
            origin="agent",
            agent=AgentIdentity(
                parent_run_id="run_parent",
                parent_thread_id=root.id,
                path="root/budget-child",
                depth=1,
            ),
        )[0]
        monkeypatch.setenv(AGENT_TREE_MAX_TOKENS_ENV, "9999")
        snapshot = store.agent_tree_budget_snapshot(child.id)
        assert snapshot.root_thread_id == root.id
        assert snapshot.budget.max_total_tokens == 5000
        assert snapshot.budget.max_model_calls == 7
        store.rebuild_projections()
        rebuilt = store.agent_tree_budget_snapshot(child.id)
        assert rebuilt.budget == snapshot.budget
    finally:
        store.close()


def test_agent_tree_resources_aggregate_runs_tokens_calls_and_active_agents(
    tmp_path: Path,
) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        root, _ = store.create_thread("Root")
        root_run = prepare_turn(
            store,
            thread_id=root.id,
            branch_id=root.default_branch_id,
            content="root task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        _complete_model_call(
            store,
            run_id=root_run.run_id,
            usage=ModelUsage(input_tokens=6, output_tokens=4, total_tokens=10),
        )
        store.terminalize_run(root_run.run_id, "completed")

        child = store.create_thread_once(
            "Child",
            "resource-child",
            origin="agent",
            agent=AgentIdentity(
                parent_run_id=root_run.run_id,
                parent_thread_id=root.id,
                path="root/child",
                depth=1,
            ),
        )[0]
        child_run = prepare_turn(
            store,
            thread_id=child.id,
            branch_id=child.default_branch_id,
            content="child task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        _complete_model_call(
            store,
            run_id=child_run.run_id,
            usage=ModelUsage(
                input_tokens=12,
                output_tokens=8,
                total_tokens=20,
                cached_input_tokens=2,
                reasoning_output_tokens=1,
            ),
        )
        store.queue_agent_message(
            target_thread_id=child.id,
            source_thread_id=root.id,
            source_task_name="root",
            content="pending child guidance",
            client_request_id="resource-mailbox",
        )

        snapshot = store.agent_tree_budget_snapshot(child.id)
        resources = snapshot.resources
        assert snapshot.root_thread_id == root.id
        assert resources.input_tokens == 18
        assert resources.output_tokens == 12
        assert resources.cached_input_tokens == 2
        assert resources.reasoning_output_tokens == 1
        assert resources.total_tokens == 30
        assert resources.model_calls == 2
        assert resources.run_count == 2
        assert resources.agent_count == 1
        assert resources.active_agent_count == 1
        assert resources.active_run_count == 1
        assert resources.pending_mailbox_count == 1

        store.rebuild_projections()
        rebuilt = store.agent_tree_budget_snapshot(child.id)
        assert rebuilt.budget == snapshot.budget
        assert rebuilt.resources.total_tokens == 30
        assert rebuilt.resources.model_calls == 2
        assert rebuilt.resources.active_agent_count == 1
    finally:
        store.close()


def test_agent_tree_budget_assertions_are_stage_aware(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        monkeypatch.setenv(AGENT_TREE_MAX_TOKENS_ENV, "10")
        token_root, _ = store.create_thread("Token root")
        token_run = prepare_turn(
            store,
            thread_id=token_root.id,
            branch_id=token_root.default_branch_id,
            content="token task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        _complete_model_call(
            store,
            run_id=token_run.run_id,
            usage=ModelUsage(input_tokens=7, output_tokens=4, total_tokens=11),
        )
        with pytest.raises(AgentTreeBudgetExceededError) as tokens:
            store.assert_agent_tree_budget(
                token_run.run_id,
                phase="model_call",
                after_usage=True,
            )
        assert tokens.value.limit_kind == "total_tokens"

        monkeypatch.delenv(AGENT_TREE_MAX_TOKENS_ENV)
        monkeypatch.setenv(AGENT_TREE_MAX_MODEL_CALLS_ENV, "1")
        call_root, _ = store.create_thread("Call root")
        call_run = prepare_turn(
            store,
            thread_id=call_root.id,
            branch_id=call_root.default_branch_id,
            content="call task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        _complete_model_call(
            store,
            run_id=call_run.run_id,
            usage=ModelUsage(input_tokens=2, output_tokens=1, total_tokens=3),
        )
        with pytest.raises(AgentTreeBudgetExceededError) as calls:
            store.assert_agent_tree_budget(call_run.run_id, phase="model_call")
        assert calls.value.limit_kind == "model_calls"

        monkeypatch.delenv(AGENT_TREE_MAX_MODEL_CALLS_ENV)
        monkeypatch.setenv(AGENT_TREE_MAX_ACTIVE_AGENTS_ENV, "1")
        active_root, _ = store.create_thread("Active root")
        active_root_run = prepare_turn(
            store,
            thread_id=active_root.id,
            branch_id=active_root.default_branch_id,
            content="active root task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        child = store.create_thread_once(
            "Child",
            "active-child",
            origin="agent",
            agent=AgentIdentity(
                parent_run_id=active_root_run.run_id,
                parent_thread_id=active_root.id,
                path="root/child",
                depth=1,
            ),
        )[0]
        prepare_turn(
            store,
            thread_id=child.id,
            branch_id=child.default_branch_id,
            content="active child",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        with pytest.raises(AgentTreeBudgetExceededError) as active:
            store.assert_agent_tree_budget(active_root_run.run_id, phase="spawn")
        assert active.value.limit_kind == "active_agents"
    finally:
        store.close()


def test_agent_tree_wall_budget_uses_run_elapsed_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(AGENT_TREE_MAX_WALL_SECONDS_ENV, "1")
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        root, _ = store.create_thread("Wall root")
        run = prepare_turn(
            store,
            thread_id=root.id,
            branch_id=root.default_branch_id,
            content="wall task",
            provider_id="scripted",
            model_id="scripted-v1",
        )
        store.mark_run_running(run.run_id)
        with store._connection:
            store._connection.execute(
                "UPDATE runs SET started_at = ? WHERE id = ?",
                ("2020-01-01T00:00:00.000Z", run.run_id),
            )
        with pytest.raises(AgentTreeBudgetExceededError) as wall:
            store.assert_agent_tree_budget(run.run_id, phase="model_call")
        assert wall.value.limit_kind == "wall_seconds"
    finally:
        store.close()
