"""Codex-style Agent spawn, completion delivery, and bounded waits."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from ikaros_runtime.agent import (
    AgentLoop,
    AgentScheduler,
    ContextBuilder,
    ModelInputPlanner,
)
from ikaros_runtime.cancellation import CancellationToken
from ikaros_runtime.domain import JournalEvent, JsonObject
from ikaros_runtime.providers.base import (
    ProviderEvent,
    ProviderRequest,
    ResponseCompleted,
    TextDelta,
    ToolCallCompleted,
)
from ikaros_runtime.services.subagents import (
    DEFAULT_SUBAGENT_MAX_DEPTH,
    MAX_SUBAGENT_MAX_DEPTH,
    MIN_SUBAGENT_MAX_DEPTH,
    SUBAGENT_MAX_ACTIVE_PER_RUN,
    SUBAGENT_MAX_DEPTH_ENV,
    SubagentError,
    SubagentService,
    subagent_depth_limit,
)
from ikaros_runtime.storage import SqliteRuntimeStore
from ikaros_runtime.storage.context_history import select_context_revision
from ikaros_runtime.tools import (
    FullAccessPolicy,
    SpawnAgentTool,
    ToolCall,
    ToolExecutionContext,
    ToolExecutor,
    ToolRegistry,
    WaitAgentTool,
)

from .helpers import prepare_turn


class _DelayDispatchProvider:
    """Parent dispatches, then completes; children sleep before answering."""

    id = "scripted"
    model_id = "scripted-v1"

    def __init__(self, child_delay: float = 0.25) -> None:
        self.child_delay = child_delay

    async def stream(
        self,
        request: ProviderRequest,
        *,
        cancellation: CancellationToken,
    ) -> AsyncIterator[ProviderEvent]:
        users = [message.content for message in request.messages if message.role == "user"]
        tool_results = [message for message in request.messages if message.role == "tool"]
        last_user = users[-1] if users else ""
        if last_user == "parent task":
            if not tool_results:
                yield ToolCallCompleted(
                    ToolCall(
                        id="call_dispatch_child",
                        name="spawn_agent",
                        arguments={
                            "message": "child task",
                            "task_name": "child work",
                        },
                    )
                )
                yield ResponseCompleted()
                return
            yield TextDelta("parent done")
            yield ResponseCompleted()
            return
        await cancellation.sleep(self.child_delay)
        yield TextDelta("child finished")
        yield ResponseCompleted()


class _NestingProvider:
    """Every child spawns one more child until the configured depth is rejected."""

    id = "scripted"
    model_id = "scripted-v1"

    async def stream(
        self,
        request: ProviderRequest,
        *,
        cancellation: CancellationToken,
    ) -> AsyncIterator[ProviderEvent]:
        del cancellation
        users = [message.content for message in request.messages if message.role == "user"]
        tool_results = [message for message in request.messages if message.role == "tool"]
        latest_user = users[-1] if users else request.messages[0].content
        if tool_results:
            latest = json.loads(tool_results[-1].content)
            if latest.get("errorCode") == "subagent_depth_limit":
                yield TextDelta("depth limit reached")
            else:
                yield TextDelta(f"finished {latest_user}")
            yield ResponseCompleted()
            return
        yield ToolCallCompleted(
            ToolCall(
                id=f"call_nesting_{latest_user}",
                name="spawn_agent",
                arguments={
                    "message": f"{latest_user} child",
                    "task_name": f"{latest_user} child"[:200],
                },
            )
        )
        yield ResponseCompleted()


class _RecordingBackend:
    def __init__(self, spawn_payload: JsonObject, wait_payload: JsonObject) -> None:
        self.spawn_payload = spawn_payload
        self.wait_payload = wait_payload
        self.spawn_calls: list[dict[str, object]] = []
        self.wait_calls: list[dict[str, object]] = []

    async def spawn(self, **kwargs: object) -> JsonObject:
        self.spawn_calls.append(kwargs)
        return self.spawn_payload

    async def wait(self, **kwargs: object) -> JsonObject:
        self.wait_calls.append(kwargs)
        return self.wait_payload


@dataclass
class _Harness:
    store: SqliteRuntimeStore
    service: SubagentService
    events: list[JournalEvent]
    loop: AgentLoop
    scheduler: AgentScheduler
    parent_run_id: str
    parent_thread_id: str
    parent_branch_id: str
    enqueued: list[str]
    baseline_seq: int

    async def aclose(self) -> None:
        self.service.close()
        await self.scheduler.close()
        self.store.close()


def _setup(
    tmp_path: Path,
    *,
    provider: Any,
    max_depth: int = DEFAULT_SUBAGENT_MAX_DEPTH,
    max_workers: int = 2,
    max_active_per_run: int = SUBAGENT_MAX_ACTIVE_PER_RUN,
    parent_content: str = "parent task",
) -> _Harness:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    events: list[JournalEvent] = []
    enqueued: list[str] = []
    runtime: dict[str, Any] = {}

    async def publish(event: JournalEvent) -> None:
        events.append(event)

    async def enqueue(run_id: str) -> None:
        enqueued.append(run_id)
        await runtime["scheduler"].enqueue(run_id)

    service = SubagentService(
        store=store,
        publish=publish,
        enqueue=enqueue,
        max_depth=max_depth,
        max_active_per_run=max_active_per_run,
    )
    executor = ToolExecutor(
        ToolRegistry([SpawnAgentTool(service), WaitAgentTool(service)]),
        FullAccessPolicy(),
    )

    async def notify(config: Any, status: str) -> None:
        await service.notify_run_terminal(config.run_id, status)

    loop = AgentLoop(
        store,
        {_DelayDispatchProvider.id: provider},
        publish,
        executor,
        on_run_terminal=notify,
    )
    runtime["loop"] = loop
    scheduler = AgentScheduler(loop, max_workers=max_workers)
    runtime["scheduler"] = scheduler
    scheduler.start()
    thread, _created = store.create_thread("Parent")
    turn = prepare_turn(
        store,
        thread_id=thread.id,
        branch_id=thread.default_branch_id,
        content=parent_content,
        provider_id="scripted",
        model_id="scripted-v1",
        tools=executor.definitions,
    )
    return _Harness(
        store=store,
        service=service,
        events=events,
        loop=loop,
        scheduler=scheduler,
        parent_run_id=turn.run_id,
        parent_thread_id=thread.id,
        parent_branch_id=thread.default_branch_id,
        enqueued=enqueued,
        baseline_seq=store.latest_sequence(),
    )


async def _wait_for_status(
    store: SqliteRuntimeStore,
    run_id: str,
    expected: set[str],
    *,
    deadline_seconds: float = 5.0,
) -> str:
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    while True:
        status = store.run_status(run_id)
        if status in expected:
            return status
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(
                f"run {run_id} did not reach {sorted(expected)}; last status {status}"
            )
        await asyncio.sleep(0.01)


async def _wait_for_agent_runs_to_settle(
    store: SqliteRuntimeStore,
    *,
    deadline_seconds: float = 5.0,
) -> list[str]:
    deadline = asyncio.get_running_loop().time() + deadline_seconds
    while True:
        rows = store._connection.execute(
            "SELECT id FROM threads WHERE origin = 'agent' ORDER BY created_at, id"
        ).fetchall()
        thread_ids = [str(row["id"]) for row in rows]
        statuses = [
            store.run_status(store.latest_run_id_for_thread(thread_id))
            for thread_id in thread_ids
        ]
        if thread_ids and all(
            status in {"completed", "failed", "cancelled"} for status in statuses
        ):
            return thread_ids
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(f"Agent Runs did not settle; statuses={statuses}")
        await asyncio.sleep(0.01)


def _agent_thread(store: SqliteRuntimeStore) -> str:
    rows = store._connection.execute(
        "SELECT id FROM threads WHERE origin = 'agent' ORDER BY created_at, id"
    ).fetchall()
    assert len(rows) == 1
    return str(rows[0]["id"])


def _assert_publishes_every_journal_event(harness: _Harness) -> None:
    persisted, _latest = harness.store.replay_events(harness.baseline_seq, 10_000)
    assert [event.seq for event in harness.events] == [event.seq for event in persisted]


def test_subagent_depth_limit_environment() -> None:
    assert DEFAULT_SUBAGENT_MAX_DEPTH == 2
    assert MIN_SUBAGENT_MAX_DEPTH == 1
    assert MAX_SUBAGENT_MAX_DEPTH == 8
    assert subagent_depth_limit({}) == 2
    assert subagent_depth_limit({SUBAGENT_MAX_DEPTH_ENV: "3"}) == 3
    for raw in ("0", "9", "not-a-number", ""):
        with pytest.raises(ValueError):
            subagent_depth_limit({SUBAGENT_MAX_DEPTH_ENV: raw})


@pytest.mark.asyncio
async def test_spawn_agent_nests_to_configured_depth_and_rejects_beyond(
    tmp_path: Path,
) -> None:
    harness = _setup(tmp_path, provider=_NestingProvider(), max_depth=2, max_workers=4)
    try:
        await harness.loop.run(harness.parent_run_id, CancellationToken())
        thread_ids = await _wait_for_agent_runs_to_settle(harness.store)
        assert len(thread_ids) == 2
        depths = {
            harness.store.agent_identity(thread_id).depth  # type: ignore[union-attr]
            for thread_id in thread_ids
        }
        assert depths == {1, 2}
        notice_count = harness.store._connection.execute(
            "SELECT count(*) FROM agent_notices"
        ).fetchone()[0]
        assert notice_count == 2
        _assert_publishes_every_journal_event(harness)
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_spawn_returns_before_child_and_completion_is_model_visible(
    tmp_path: Path,
) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.25),
        max_workers=2,
    )
    try:
        await harness.loop.run(harness.parent_run_id, CancellationToken())
        assert harness.store.run_status(harness.parent_run_id) == "completed"
        child_thread_id = _agent_thread(harness.store)
        child_run_id = harness.store.latest_run_id_for_thread(child_thread_id)
        assert harness.store.run_status(child_run_id) in {"queued", "running"}
        await _wait_for_status(harness.store, child_run_id, {"completed"})

        page = harness.store.list_turn_page(
            thread_id=harness.parent_thread_id,
            branch_id=harness.parent_branch_id,
            cursor=None,
            limit=10,
        )
        assert page.turns[0].notices
        notice = page.turns[0].notices[0]
        assert notice.child_thread_id == child_thread_id
        assert notice.task_name == "root/child-work"

        harness.store.rebuild_projections()
        rebuilt = harness.store._connection.execute(
            "SELECT child_run_id, summary FROM agent_notices"
        ).fetchall()
        assert [(str(row["child_run_id"]), str(row["summary"])) for row in rebuilt] == [
            (child_run_id, "child finished")
        ]

        next_turn = prepare_turn(
            harness.store,
            thread_id=harness.parent_thread_id,
            branch_id=harness.parent_branch_id,
            content="review child result",
            provider_id="scripted",
            model_id="scripted-v1",
            tools=harness.loop._tool_executor.definitions if harness.loop._tool_executor else (),
        )
        config = harness.store.get_run_config(next_turn.run_id)
        snapshot, records = select_context_revision(
            harness.store._connection,
            branch_id=harness.parent_branch_id,
            turn_id=next_turn.turn_id,
            run_id=next_turn.run_id,
            config=config,
        )
        notice_records = [record for record in records if record.kind == "agent_notice"]
        assert len(notice_records) == 1
        request = ContextBuilder().build_request(
            ModelInputPlanner().build_plan(
                config=config,
                items=tuple(record.to_context_item() for record in records),
                budget_snapshot=snapshot.budget,
            )
        )
        fragment_messages = [
            message.content
            for message in request.messages
            if message.role == "user" and "<subagent_notification>" in message.content
        ]
        assert len(fragment_messages) == 1
        assert "child finished" in fragment_messages[0]
        assert "root/child-work" in fragment_messages[0]
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_parent_cancellation_does_not_cancel_an_accepted_child(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.15),
        max_workers=2,
    )
    parent_token = CancellationToken()
    try:
        payload = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_direct_spawn",
            message="child task",
            task_name="direct child",
            cancellation=parent_token,
        )
        child_run_id = str(payload["runId"])
        parent_token.cancel()
        result = await harness.service.wait(
            thread_id=str(payload["threadId"]),
            timeout_ms=2_000,
            cancellation=CancellationToken(),
        )
        assert result["status"] == "completed"
        assert result["summary"] == "child finished"
        assert harness.store.run_status(child_run_id) == "completed"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_wait_agent_timeout_does_not_cancel_child(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.2),
        max_workers=2,
    )
    try:
        payload = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_wait_timeout",
            message="child task",
            task_name="wait child",
            cancellation=CancellationToken(),
        )
        thread_id = str(payload["threadId"])
        run_id = str(payload["runId"])
        timed = await harness.service.wait(
            thread_id=thread_id,
            timeout_ms=10,
            cancellation=CancellationToken(),
        )
        assert timed["timedOut"] is True
        assert timed["status"] in {"queued", "running"}
        assert harness.store.run_status(run_id) in {"queued", "running"}
        completed = await harness.service.wait(
            thread_id=thread_id,
            timeout_ms=2_000,
            cancellation=CancellationToken(),
        )
        assert completed["timedOut"] is False
        assert completed["status"] == "completed"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_spawn_is_idempotent_and_enforces_active_limit(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=4,
    )
    try:
        first = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_idempotent",
            message="child task",
            task_name="idempotent child",
            cancellation=CancellationToken(),
        )
        second = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_idempotent",
            message="child task",
            task_name="idempotent child",
            cancellation=CancellationToken(),
        )
        assert first["threadId"] == second["threadId"]
        assert first["runId"] == second["runId"]
        assert harness.enqueued.count(str(first["runId"])) == 1

        spawned = [first]
        for index in range(1, SUBAGENT_MAX_ACTIVE_PER_RUN):
            spawned.append(
                await harness.service.spawn(
                    parent_run_id=harness.parent_run_id,
                    request_id=f"item_limit_{index}",
                    message="child task",
                    task_name=f"limit child {index}",
                    cancellation=CancellationToken(),
                )
            )
        with pytest.raises(SubagentError) as raised:
            await harness.service.spawn(
                parent_run_id=harness.parent_run_id,
                request_id="item_limit_overflow",
                message="child task",
                task_name="limit overflow",
                cancellation=CancellationToken(),
            )
        assert raised.value.code == "subagent_concurrency_limit"
        assert len(spawned) == SUBAGENT_MAX_ACTIVE_PER_RUN
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_agent_tools_validate_arguments_and_return_receipts() -> None:
    backend = _RecordingBackend(
        {
            "threadId": "thread_child",
            "runId": "run_child",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "queued",
            "summary": "",
        },
        {
            "threadId": "thread_child",
            "runId": "run_child",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "completed",
            "summary": "done",
            "timedOut": False,
        },
    )
    context = ToolExecutionContext("run_parent", 1, "item_child", "thread_parent", None)
    spawn = SpawnAgentTool(backend)
    missing = await spawn.execute(
        ToolCall("call_missing", "spawn_agent", {"message": "x"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert not missing.ok
    assert missing.details["errorCode"] == "invalid_arguments"
    legacy = await spawn.execute(
        ToolCall("call_legacy", "spawn_agent", {"prompt": "x", "title": "Child"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert not legacy.ok
    accepted = await spawn.execute(
        ToolCall(
            "call_spawn",
            "spawn_agent",
            {"message": "do it", "task_name": "Child"},
        ),
        cancellation=CancellationToken(),
        context=context,
    )
    assert accepted.ok
    assert accepted.details["threadId"] == "thread_child"
    assert backend.spawn_calls[-1]["message"] == "do it"
    assert backend.spawn_calls[-1]["task_name"] == "Child"

    wait = WaitAgentTool(backend)
    waited = await wait.execute(
        ToolCall("call_wait", "wait_agent", {"threadId": "thread_child"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert waited.ok
    assert waited.output == "done"
    assert backend.wait_calls[-1]["timeout_ms"] == 30_000
    assert waited.details["status"] == "completed"


@pytest.mark.asyncio
async def test_agent_notice_content_escapes_wrapper_markers(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=2,
    )
    try:
        await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_direct",
            message="child task",
            task_name="direct child",
            cancellation=CancellationToken(),
        )
        child_thread_id = _agent_thread(harness.store)
        child_run_id = harness.store.latest_run_id_for_thread(child_thread_id)
        await _wait_for_status(harness.store, child_run_id, {"completed"})
        row = harness.store._connection.execute(
            "SELECT content FROM agent_notices"
        ).fetchone()
        assert row is not None
        assert row["content"].count("</subagent_notification>") == 1
        assert "\\u003c/subagent_notification\\u003e" not in row["content"]
    finally:
        await harness.aclose()


def test_tool_registry_contains_spawn_and_wait_once(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        async def publish(event: JournalEvent) -> None:
            del event

        service = SubagentService(store=store, publish=publish)
        registry = ToolRegistry([SpawnAgentTool(service), WaitAgentTool(service)])
        assert tuple(definition.name for definition in registry.definitions) == (
            "spawn_agent",
            "wait_agent",
        )
        assert registry.definitions[0].mutating is True
        assert registry.definitions[1].mutating is False
    finally:
        store.close()


@pytest.mark.asyncio
async def test_spawn_tool_reports_child_unavailable_without_scheduler(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        async def publish(event: JournalEvent) -> None:
            del event

        service = SubagentService(store=store, publish=publish)
        thread, _event = store.create_thread("Parent")
        turn = prepare_turn(
            store,
            thread_id=thread.id,
            branch_id=thread.default_branch_id,
            content="parent task",
            provider_id="scripted",
            model_id="scripted-v1",
            tools=(),
        )
        tool = SpawnAgentTool(service)
        result = await tool.execute(
            ToolCall(
                "call_spawn",
                "spawn_agent",
                {"message": "child", "task_name": "child"},
            ),
            cancellation=CancellationToken(),
            context=ToolExecutionContext(
                turn.run_id,
                1,
                "item_spawn",
                thread.id,
                None,
            ),
        )
        assert not result.ok
        assert result.details["errorCode"] == "subagent_unavailable"
    finally:
        store.close()
