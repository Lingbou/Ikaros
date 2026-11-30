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
from ikaros_runtime.agent.scheduler import AgentCapacityError
from ikaros_runtime.agent_communication import render_agent_message_content
from ikaros_runtime.agent_control import (
    AGENT_MAX_ACTIVE_PER_RUN,
    AGENT_MAX_DEPTH_ENV,
    DEFAULT_AGENT_MAX_DEPTH,
    MAX_AGENT_MAX_DEPTH,
    MIN_AGENT_MAX_DEPTH,
    AgentControlError,
    AgentControlService,
    AgentRegistry,
    agent_depth_limit,
)
from ikaros_runtime.agent_control.sqlite_adapter import sqlite_agent_control_ports
from ikaros_runtime.cancellation import CancellationToken
from ikaros_runtime.domain import JournalEvent, JsonObject
from ikaros_runtime.providers.base import (
    ProviderEvent,
    ProviderRequest,
    ResponseCompleted,
    TextDelta,
    ToolCallCompleted,
)
from ikaros_runtime.run_input import ProviderExecutionSnapshot
from ikaros_runtime.services.threads import ThreadService
from ikaros_runtime.storage import SqliteRuntimeStore
from ikaros_runtime.storage.context_history import select_context_revision
from ikaros_runtime.tools import (
    CloseAgentTool,
    FollowupTaskTool,
    FullAccessPolicy,
    InterruptAgentTool,
    ListAgentsTool,
    SendMessageTool,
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
            if latest.get("errorCode") == "agent_depth_limit":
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


class _AlwaysListAgentsProvider:
    """Keep requesting a harmless Agent list so the next model call is gated."""

    id = "scripted"
    model_id = "scripted-v1"

    async def stream(
        self,
        request: ProviderRequest,
        *,
        cancellation: CancellationToken,
    ) -> AsyncIterator[ProviderEvent]:
        del request, cancellation
        yield ToolCallCompleted(
            ToolCall(id="call_list_budget", name="list_agents", arguments={})
        )
        yield ResponseCompleted()

class _CapacityProbeProvider:
    """A parent attempts one spawn while it owns the only scheduler worker."""

    id = "scripted"
    model_id = "scripted-v1"

    async def stream(
        self,
        request: ProviderRequest,
        *,
        cancellation: CancellationToken,
    ) -> AsyncIterator[ProviderEvent]:
        del cancellation
        tool_results = [message for message in request.messages if message.role == "tool"]
        if tool_results:
            yield TextDelta("capacity probe complete")
            yield ResponseCompleted()
            return
        yield ToolCallCompleted(
            ToolCall(
                id="call_capacity_probe",
                name="spawn_agent",
                arguments={"message": "child task", "task_name": "capacity child"},
            )
        )
        yield ResponseCompleted()


class _RecordingBackend:
    def __init__(
        self,
        spawn_payload: JsonObject,
        wait_payload: JsonObject,
        *,
        list_payload: tuple[JsonObject, ...] = (),
        send_payload: JsonObject | None = None,
        followup_payload: JsonObject | None = None,
        interrupt_payload: JsonObject | None = None,
        close_payload: JsonObject | None = None,
    ) -> None:
        self.spawn_payload = spawn_payload
        self.wait_payload = wait_payload
        self.list_payload = list_payload
        self.send_payload = send_payload or {}
        self.followup_payload = followup_payload or {}
        self.interrupt_payload = interrupt_payload or {}
        self.close_payload = close_payload or {}
        self.spawn_calls: list[dict[str, object]] = []
        self.wait_calls: list[dict[str, object]] = []
        self.list_calls: list[dict[str, object]] = []
        self.send_calls: list[dict[str, object]] = []
        self.followup_calls: list[dict[str, object]] = []
        self.interrupt_calls: list[dict[str, object]] = []
        self.close_calls: list[dict[str, object]] = []

    async def spawn(self, **kwargs: object) -> JsonObject:
        self.spawn_calls.append(kwargs)
        return self.spawn_payload

    async def wait(self, **kwargs: object) -> JsonObject:
        self.wait_calls.append(kwargs)
        return self.wait_payload

    async def list_agents(self, **kwargs: object) -> tuple[JsonObject, ...]:
        self.list_calls.append(kwargs)
        return self.list_payload

    async def send_message(self, **kwargs: object) -> JsonObject:
        self.send_calls.append(kwargs)
        return self.send_payload

    async def followup_task(self, **kwargs: object) -> JsonObject:
        self.followup_calls.append(kwargs)
        return self.followup_payload

    async def interrupt(self, **kwargs: object) -> JsonObject:
        self.interrupt_calls.append(kwargs)
        return self.interrupt_payload

    async def close_agent(self, **kwargs: object) -> JsonObject:
        self.close_calls.append(kwargs)
        return self.close_payload


@dataclass
class _Harness:
    store: SqliteRuntimeStore
    service: AgentControlService
    events: list[JournalEvent]
    loop: AgentLoop
    scheduler: AgentScheduler
    parent_run_id: str
    parent_thread_id: str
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
    max_depth: int = DEFAULT_AGENT_MAX_DEPTH,
    max_workers: int = 2,
    max_active_per_run: int = AGENT_MAX_ACTIVE_PER_RUN,
    parent_content: str = "parent task",
) -> _Harness:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    events: list[JournalEvent] = []
    enqueued: list[str] = []
    runtime: dict[str, Any] = {}

    async def publish(event: JournalEvent) -> None:
        events.append(event)

    async def enqueue(run_id: str, capacity: Any) -> None:
        enqueued.append(run_id)
        await runtime["scheduler"].enqueue_reserved(run_id, capacity)

    def reserve_capacity() -> Any:
        return runtime["scheduler"].reserve_agent_slot()

    async def cancel_run(run_id: str) -> bool:
        return await runtime["scheduler"].cancel(run_id)

    async def steer_run(run_id: str, content: str, request_id: str) -> bool:
        return await runtime["scheduler"].steer(run_id, content, request_id)

    def resolve_execution(
        provider_id: str,
        model_id: str,
        reasoning_effort: str | None,
    ) -> ProviderExecutionSnapshot:
        custom = runtime.get("resolve_execution")
        if custom is not None:
            return custom(provider_id, model_id, reasoning_effort)
        if provider_id != "scripted" or model_id not in {
            "scripted-v1",
            "scripted-v2",
            "scripted-no-tools",
        }:
            raise ValueError("provider or model is not configured")
        return ProviderExecutionSnapshot(
            provider_id=provider_id,
            origin="test",
            base_url=None,
            model_id=model_id,
            supports_tools=model_id != "scripted-no-tools",
            context_window=32768,
            reasoning_effort=reasoning_effort,
        )

    threads = ThreadService(store, lambda _value: None)
    service = AgentControlService(
        ports=sqlite_agent_control_ports(store),
        publish=publish,
        enqueue=enqueue,
        reserve_capacity=reserve_capacity,
        cancel_run=cancel_run,
        steer_run=steer_run,
        resolve_execution=resolve_execution,
        threads=threads,
        max_depth=max_depth,
        max_active_per_run=max_active_per_run,
    )
    executor = ToolExecutor(
        ToolRegistry(
            [
                SpawnAgentTool(service),
                WaitAgentTool(service),
                SendMessageTool(service),
                FollowupTaskTool(service),
                ListAgentsTool(service),
                InterruptAgentTool(service),
                CloseAgentTool(service),
            ]
        ),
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


def test_agent_depth_limit_environment() -> None:
    assert DEFAULT_AGENT_MAX_DEPTH == 2
    assert MIN_AGENT_MAX_DEPTH == 1
    assert MAX_AGENT_MAX_DEPTH == 8
    assert agent_depth_limit({}) == 2
    assert agent_depth_limit({AGENT_MAX_DEPTH_ENV: "3"}) == 3
    for raw in ("0", "9", "not-a-number", ""):
        with pytest.raises(ValueError):
            agent_depth_limit({AGENT_MAX_DEPTH_ENV: raw})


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
            content="review child result",
            provider_id="scripted",
            model_id="scripted-v1",
            tools=harness.loop._tool_executor.definitions if harness.loop._tool_executor else (),
        )
        config = harness.store.get_run_config(next_turn.run_id)
        snapshot, records = select_context_revision(
            harness.store._connection,
            thread_id=harness.parent_thread_id,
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
            caller_thread_id=harness.parent_thread_id,
            target=str(payload["threadId"]),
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
            caller_thread_id=harness.parent_thread_id,
            target=thread_id,
            timeout_ms=10,
            cancellation=CancellationToken(),
        )
        assert timed["timedOut"] is True
        assert timed["status"] in {"queued", "running"}
        assert harness.store.run_status(run_id) in {"queued", "running"}
        completed = await harness.service.wait(
            caller_thread_id=harness.parent_thread_id,
            target=thread_id,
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
        max_workers=5,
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
        for index in range(1, AGENT_MAX_ACTIVE_PER_RUN):
            spawned.append(
                await harness.service.spawn(
                    parent_run_id=harness.parent_run_id,
                    request_id=f"item_limit_{index}",
                    message="child task",
                    task_name=f"limit child {index}",
                    cancellation=CancellationToken(),
                )
            )
        with pytest.raises(AgentControlError) as raised:
            await harness.service.spawn(
                parent_run_id=harness.parent_run_id,
                request_id="item_limit_overflow",
                message="child task",
                task_name="limit overflow",
                cancellation=CancellationToken(),
            )
        assert raised.value.code == "agent_concurrency_limit"
        assert len(spawned) == AGENT_MAX_ACTIVE_PER_RUN
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_spawn_replay_bypasses_active_limit_and_capacity(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=2,
        max_active_per_run=1,
    )
    try:
        first = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_replay_at_limit",
            message="child task",
            task_name="replay child",
            cancellation=CancellationToken(),
        )
        await _wait_for_status(harness.store, str(first["runId"]), {"running"})

        replay = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_replay_at_limit",
            message="child task",
            task_name="replay child",
            cancellation=CancellationToken(),
        )

        assert replay["threadId"] == first["threadId"]
        assert replay["runId"] == first["runId"]
        assert harness.enqueued.count(str(first["runId"])) == 1
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_spawn_failure_releases_its_capacity_lease(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=2,
        max_active_per_run=1,
    )
    try:
        first = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_capacity_holder",
            message="child task",
            task_name="capacity holder",
            cancellation=CancellationToken(),
        )
        await _wait_for_status(harness.store, str(first["runId"]), {"running"})

        for index in range(2):
            with pytest.raises(AgentControlError) as raised:
                await harness.service.spawn(
                    parent_run_id=harness.parent_run_id,
                    request_id=f"item_capacity_failure_{index}",
                    message="child task",
                    task_name=f"capacity failure {index}",
                    cancellation=CancellationToken(),
                )
            assert raised.value.code == "agent_concurrency_limit"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_completed_child_releases_scheduler_capacity(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.1),
        max_workers=2,
    )
    try:
        payload = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_capacity_completion",
            message="child task",
            task_name="capacity completion",
            cancellation=CancellationToken(),
        )
        run_id = str(payload["runId"])
        await _wait_for_status(harness.store, run_id, {"running"})
        assert harness.store.active_agent_child_count(harness.parent_run_id) == 1
        assert harness.store.agent_parent_run_id_for_child_run(run_id) == harness.parent_run_id

        await _wait_for_status(harness.store, run_id, {"completed"})
        assert harness.store.active_agent_child_count(harness.parent_run_id) == 0
        await asyncio.sleep(0)

        lease = harness.scheduler.reserve_agent_slot()
        assert lease.active
        lease.release()
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_scheduler_close_releases_unbound_agent_capacity(tmp_path: Path) -> None:
    del tmp_path

    class IdleExecutor:
        async def run(self, run_id: str, cancellation: CancellationToken) -> None:
            del run_id, cancellation

        async def cancel(self, run_id: str) -> None:
            del run_id

        def run_thread_id(self, run_id: str) -> str:
            return run_id

    scheduler = AgentScheduler(IdleExecutor(), max_workers=1)
    scheduler.start()
    lease = scheduler.reserve_agent_slot()
    assert lease.active

    await scheduler.close()

    assert lease.active is False
    with pytest.raises(AgentCapacityError):
        scheduler.reserve_agent_slot()


@pytest.mark.asyncio
async def test_scheduler_can_steer_a_queued_run(tmp_path: Path) -> None:
    del tmp_path

    class SteeringExecutor:
        def __init__(self) -> None:
            self.started = asyncio.Event()
            self.steers: list[tuple[str, str, str]] = []

        async def run(self, run_id: str, cancellation: CancellationToken) -> None:
            del run_id
            self.started.set()
            try:
                await cancellation.sleep(60)
            except Exception:
                return

        async def cancel(self, run_id: str) -> None:
            del run_id

        def run_thread_id(self, run_id: str) -> str:
            return run_id

        async def steer(
            self,
            run_id: str,
            content: str,
            request_id: str,
            attachments: object = (),
        ) -> bool:
            del attachments
            self.steers.append((run_id, content, request_id))
            return True

    executor = SteeringExecutor()
    scheduler = AgentScheduler(executor, max_workers=1)
    scheduler.start()
    try:
        await scheduler.enqueue("run-blocker")
        await asyncio.wait_for(executor.started.wait(), timeout=1)
        await scheduler.enqueue("run-queued")

        assert await scheduler.steer("run-queued", "guidance", "request-1") is True
        assert executor.steers == [("run-queued", "guidance", "request-1")]
        assert await scheduler.cancel("run-queued") is True
        assert await scheduler.cancel("run-blocker") is True
    finally:
        await asyncio.wait_for(scheduler.close(), timeout=2)


def test_store_persists_steer_input_for_a_queued_run(tmp_path: Path) -> None:
    store = SqliteRuntimeStore(tmp_path / "state.db")
    try:
        thread, _ = store.create_thread("Queued steer")
        turn = prepare_turn(
            store,
            thread_id=thread.id,
            content="queued task",
            provider_id="scripted",
            model_id="scripted-v1",
            tools=(),
        )
        event, created = store.append_steer_item_idempotent(
            turn.run_id,
            "guidance",
            "request-queued",
        )
        assert created is True
        assert event.type == "run.steered"
        assert store.find_steer_item(turn.run_id, "request-queued") is not None
        replay, replayed = store.append_steer_item_idempotent(
            turn.run_id,
            "guidance",
            "request-queued",
        )
        assert replayed is False
        assert replay.seq == event.seq
    finally:
        store.close()


@pytest.mark.asyncio
async def test_spawn_rejects_when_no_child_worker_capacity_exists(tmp_path: Path) -> None:
    harness = _setup(tmp_path, provider=_CapacityProbeProvider(), max_workers=1)
    try:
        await harness.scheduler.enqueue(harness.parent_run_id)
        await _wait_for_status(harness.store, harness.parent_run_id, {"completed"})
        assert harness.store.run_status(harness.parent_run_id) == "completed"
        assert harness.store.agent_threads_in_root(
            root_thread_id=harness.parent_thread_id,
            include_closed=True,
        ) == ()
        row = harness.store._connection.execute(
            """
            SELECT data_json FROM items
            WHERE run_id = ? AND kind = 'tool_result'
            ORDER BY ordinal DESC LIMIT 1
            """,
            (harness.parent_run_id,),
        ).fetchone()
        assert row is not None
        payload = json.loads(str(row["data_json"]))
        assert payload["result"]["errorCode"] == "agent_capacity_limit"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_registry_resolves_persisted_paths_and_rejects_ambiguous_nicknames(
    tmp_path: Path,
) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.3),
        max_workers=4,
    )
    try:
        first = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_named_one",
            message="child task",
            task_name="Same Nickname",
            cancellation=CancellationToken(),
        )
        second = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_named_two",
            message="child task",
            task_name="Same Nickname",
            cancellation=CancellationToken(),
        )
        assert first["taskName"] == "root/same-nickname"
        assert second["taskName"] == "root/same-nickname-2"

        registry = AgentRegistry(sqlite_agent_control_ports(harness.store).graph)
        live = registry.list_live(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        )
        assert {record.thread_id for record in live} == {
            str(first["threadId"]),
            str(second["threadId"]),
        }
        assert registry.resolve(
            caller_thread_id=harness.parent_thread_id,
            target=str(first["threadId"]),
        ).path == first["taskName"]
        assert registry.resolve(
            caller_thread_id=harness.parent_thread_id,
            target="same-nickname-2",
        ).thread_id == second["threadId"]
        with pytest.raises(AgentControlError) as ambiguous:
            registry.resolve(
                caller_thread_id=harness.parent_thread_id,
                target="Same Nickname",
            )
        assert ambiguous.value.code == "agent_target_ambiguous"
        with pytest.raises(AgentControlError) as self_target:
            registry.resolve(
                caller_thread_id=str(first["threadId"]),
                target=str(first["threadId"]),
            )
        assert self_target.value.code == "agent_self_target"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_agent_registry_survives_store_reopen(tmp_path: Path) -> None:
    database_path = tmp_path / "state.db"
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=2,
    )
    payload = await harness.service.spawn(
        parent_run_id=harness.parent_run_id,
        request_id="item_reopen_registry",
        message="child task",
        task_name="persisted child",
        cancellation=CancellationToken(),
    )
    await _wait_for_status(harness.store, str(payload["runId"]), {"completed"})
    harness.service.close()
    await harness.scheduler.close()
    harness.store.close()

    reopened = SqliteRuntimeStore(database_path)
    try:
        registry = AgentRegistry(sqlite_agent_control_ports(reopened).graph)
        live = registry.list_live(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        )
        assert [record.thread_id for record in live] == [str(payload["threadId"])]
        assert live[0].latest_run_status == "completed"
        assert live[0].parent_run_id == harness.parent_run_id
        assert (
            reopened.agent_parent_run_id_for_child_run(str(payload["runId"]))
            == harness.parent_run_id
        )
        assert registry.resolve(
            caller_thread_id=harness.parent_thread_id,
            target="root/persisted-child",
        ).thread_id == payload["threadId"]
        assert registry.resolve(
            caller_thread_id=harness.parent_thread_id,
            target="persisted-child",
        ).thread_id == payload["threadId"]
        assert registry.resolve(
            caller_thread_id=harness.parent_thread_id,
            target="persisted child",
        ).thread_id == payload["threadId"]
    finally:
        reopened.close()


@pytest.mark.asyncio
async def test_send_message_steers_active_agent_and_replays(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=2,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_send_child",
            message="child task",
            task_name="message child",
            cancellation=CancellationToken(),
        )
        thread_id = str(child["threadId"])
        run_id = str(child["runId"])
        await _wait_for_status(harness.store, run_id, {"running"})

        delivered = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_send_message",
            target=thread_id,
            message="focus on the verification step",
        )
        assert delivered["accepted"] is True
        assert delivered["delivery"] == "steered"
        assert delivered["threadId"] == thread_id
        assert delivered["runId"] == run_id

        client_request_id = f"agent-message:item_send_message:{thread_id}"
        steer = harness.store.find_steer_item(run_id, client_request_id)
        assert steer is not None
        expected = render_agent_message_content(
            kind="message",
            source_thread_id=harness.parent_thread_id,
            source_task_name="root",
            message="focus on the verification step",
        )
        assert steer["content"] == expected

        replay = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_send_message",
            target=thread_id,
            message="focus on the verification step",
        )
        assert replay["runId"] == run_id
        assert harness.store.find_steer_item(run_id, client_request_id) is not None

        await _wait_for_status(harness.store, run_id, {"completed"})
        terminal_replay = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_send_message",
            target=thread_id,
            message="focus on the verification step",
        )
        assert terminal_replay["accepted"] is True
        assert terminal_replay["delivery"] == "steered"
        assert terminal_replay["runId"] == run_id

        idle = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_send_idle",
            target=thread_id,
            message="new work",
        )
        assert idle["delivery"] == "queued"
        assert idle["pendingMailboxCount"] == 1

        resumed = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_send_after_steer",
            target=thread_id,
            message="continue after the steer",
            cancellation=CancellationToken(),
        )
        await _wait_for_status(harness.store, str(resumed["runId"]), {"completed"})
        late_replay = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_send_message",
            target=thread_id,
            message="focus on the verification step",
        )
        assert late_replay["delivery"] == "steered"
        assert late_replay["runId"] == run_id
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_followup_task_starts_work_and_resumes_closed_agent(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.3),
        max_workers=2,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_followup_child",
            message="child task",
            task_name="followup child",
            cancellation=CancellationToken(),
        )
        thread_id = str(child["threadId"])
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})

        followup = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_followup_first",
            target=thread_id,
            message="continue with the next step",
            cancellation=CancellationToken(),
        )
        followup_run_id = str(followup["runId"])
        assert followup["threadId"] == thread_id
        assert followup_run_id != child["runId"]
        await _wait_for_status(harness.store, followup_run_id, {"running"})

        replay = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_followup_first",
            target=thread_id,
            message="continue with the next step",
            cancellation=CancellationToken(),
        )
        assert replay["runId"] == followup_run_id
        with pytest.raises(AgentControlError) as busy:
            await harness.service.followup_task(
                caller_thread_id=harness.parent_thread_id,
                parent_run_id=harness.parent_run_id,
                request_id="item_followup_busy",
                target=thread_id,
                message="second task",
                cancellation=CancellationToken(),
            )
        assert busy.value.code == "agent_busy"
        await _wait_for_status(harness.store, followup_run_id, {"completed"})

        await harness.service.close_agent(
            caller_thread_id=harness.parent_thread_id,
            target=thread_id,
        )
        assert AgentRegistry(sqlite_agent_control_ports(harness.store).graph).get(thread_id).closed  # type: ignore[union-attr]

        resumed = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_followup_resumed",
            target=thread_id,
            message="resume after close",
            cancellation=CancellationToken(),
        )
        assert resumed["threadId"] == thread_id
        await _wait_for_status(harness.store, str(resumed["runId"]), {"completed"})
        reopened = AgentRegistry(sqlite_agent_control_ports(harness.store).graph).get(thread_id)
        assert reopened is not None and reopened.closed is False
        assert reopened.latest_run_status == "completed"
        assert (
            harness.store._connection.execute(
                "SELECT count(*) FROM turns WHERE thread_id = ?", (thread_id,)
            ).fetchone()[0]
            == 3
        )
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_idle_agent_message_uses_durable_queue_mailbox(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=3,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_spawn",
            message="child task",
            task_name="Mailbox child",
            cancellation=CancellationToken(),
        )
        child_thread_id = str(child["threadId"])
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})
        turns_before = harness.store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (child_thread_id,),
        ).fetchone()[0]

        queued = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_mailbox_one",
            target=child_thread_id,
            message="first queued instruction",
        )
        assert queued["delivery"] == "queued"
        assert queued["pendingMailboxCount"] == 1
        assert queued["mailboxStatus"] == "pending"
        assert harness.store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (child_thread_id,),
        ).fetchone()[0] == turns_before
        assert len(harness.store.pending_agent_mailbox_messages(child_thread_id)) == 1

        duplicate = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_mailbox_one",
            target=child_thread_id,
            message="first queued instruction",
        )
        assert duplicate["mailboxMessageId"] == queued["mailboxMessageId"]
        assert duplicate["pendingMailboxCount"] == 1
        listed = await harness.service.list_agents(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        )
        assert listed[0]["pendingMailboxCount"] == 1

        harness.store.rebuild_projections()
        rebuilt = harness.store.pending_agent_mailbox_messages(child_thread_id)
        assert len(rebuilt) == 1
        assert rebuilt[0].message_id == queued["mailboxMessageId"]
        assert rebuilt[0].status == "pending"
        assert "first queued instruction" in rebuilt[0].content

        with pytest.raises(AgentControlError) as conflict:
            await harness.service.send_message(
                caller_thread_id=harness.parent_thread_id,
                request_id="item_mailbox_one",
                target=child_thread_id,
                message="different instruction",
            )
        assert conflict.value.code == "agent_request_conflict"
        queue_events = [
            event
            for event in harness.store.replay_events(0, 10_000)[0]
            if event.type == "agent.message_queued"
        ]
        assert len(queue_events) == 1
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_followup_consumes_mailbox_fifo_and_retry_is_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=3,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_fifo_spawn",
            message="child task",
            task_name="Mailbox FIFO",
            cancellation=CancellationToken(),
        )
        child_thread_id = str(child["threadId"])
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})

        first = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_mailbox_fifo_one",
            target=child_thread_id,
            message="mailbox instruction one",
        )
        second = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_mailbox_fifo_two",
            target=child_thread_id,
            message="mailbox instruction two",
        )
        assert first["pendingMailboxCount"] == 1
        assert second["pendingMailboxCount"] == 2

        followup = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_followup",
            target=child_thread_id,
            message="continue after queued instructions",
            cancellation=CancellationToken(),
        )
        assert followup["mailboxMessageCount"] == 2
        assert followup["mailboxMessageIds"] == [
            first["mailboxMessageId"],
            second["mailboxMessageId"],
        ]
        assert followup["pendingMailboxCount"] == 0
        assert harness.store.pending_agent_mailbox_messages(child_thread_id) == ()
        content = harness.store.get_submission_user_content(str(followup["runId"]))
        assert content.index("mailbox instruction one") < content.index(
            "mailbox instruction two"
        )
        assert content.index("mailbox instruction two") < content.index(
            "continue after queued instructions"
        )

        consumed_events = [
            event
            for event in harness.store.replay_events(0, 10_000)[0]
            if event.type == "agent.message_consumed"
        ]
        assert len(consumed_events) == 1
        assert consumed_events[0].payload["messageIds"] == [
            first["mailboxMessageId"],
            second["mailboxMessageId"],
        ]
        harness.store.rebuild_projections()
        consumed_records = [
            harness.store.agent_mailbox_message_by_client_request_id(
                f"agent-message:item_mailbox_fifo_one:{child_thread_id}"
            ),
            harness.store.agent_mailbox_message_by_client_request_id(
                f"agent-message:item_mailbox_fifo_two:{child_thread_id}"
            ),
        ]
        assert all(record is not None for record in consumed_records)
        assert all(record.status == "consumed" for record in consumed_records if record)
        assert harness.store.pending_agent_mailbox_messages(child_thread_id) == ()

        await _wait_for_status(harness.store, str(followup["runId"]), {"completed"})

        def fail_resolve(*_args: object) -> ProviderExecutionSnapshot:
            raise AssertionError("idempotent follow-up retry revalidated the model profile")

        monkeypatch.setattr(harness.service, "_resolve_execution", fail_resolve)
        turn_count = harness.store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (child_thread_id,),
        ).fetchone()[0]
        retried = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_followup",
            target=child_thread_id,
            message="continue after queued instructions",
            cancellation=CancellationToken(),
        )
        assert retried["runId"] == followup["runId"]
        assert retried["mailboxMessageIds"] == followup["mailboxMessageIds"]
        assert harness.store._connection.execute(
            "SELECT COUNT(*) FROM turns WHERE thread_id = ?",
            (child_thread_id,),
        ).fetchone()[0] == turn_count

        with pytest.raises(AgentControlError) as conflict:
            await harness.service.followup_task(
                caller_thread_id=harness.parent_thread_id,
                parent_run_id=harness.parent_run_id,
                request_id="item_mailbox_followup",
                target=child_thread_id,
                message="different follow-up",
                cancellation=CancellationToken(),
            )
        assert conflict.value.code == "agent_request_conflict"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_closed_agent_mailbox_survives_until_followup_resumes(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=3,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_closed_spawn",
            message="child task",
            task_name="Closed mailbox",
            cancellation=CancellationToken(),
        )
        child_thread_id = str(child["threadId"])
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})
        closed = await harness.service.close_agent(
            caller_thread_id=harness.parent_thread_id,
            target=child_thread_id,
        )
        assert child_thread_id in closed["closedAgentIds"]

        queued = await harness.service.send_message(
            caller_thread_id=harness.parent_thread_id,
            request_id="item_mailbox_closed_message",
            target=child_thread_id,
            message="work for later",
        )
        assert queued["delivery"] == "queued"
        assert queued["pendingMailboxCount"] == 1

        resumed = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_mailbox_closed_followup",
            target=child_thread_id,
            message="resume closed agent",
            cancellation=CancellationToken(),
        )
        assert resumed["mailboxMessageCount"] == 1
        listed = await harness.service.list_agents(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        )
        assert listed[0]["archivedAt"] is None
        assert listed[0]["pendingMailboxCount"] == 0
        await _wait_for_status(harness.store, str(resumed["runId"]), {"completed"})
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_agent_execution_profile_override_and_followup_inheritance(
    tmp_path: Path,
) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=3,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_profile_child",
            message="child task",
            task_name="profile child",
            cancellation=CancellationToken(),
            provider_id="scripted",
            model_id="scripted-v2",
            reasoning_effort="high",
        )
        thread_id = str(child["threadId"])
        assert child["providerId"] == "scripted"
        assert child["modelId"] == "scripted-v2"
        assert child["reasoningEffort"] == "high"
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})

        listed = await harness.service.list_agents(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        )
        assert listed[0]["providerId"] == "scripted"
        assert listed[0]["modelId"] == "scripted-v2"
        assert listed[0]["reasoningEffort"] == "high"

        inherited = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_profile_followup",
            target=thread_id,
            message="continue with the same profile",
            cancellation=CancellationToken(),
        )
        assert inherited["providerId"] == "scripted"
        assert inherited["modelId"] == "scripted-v2"
        assert inherited["reasoningEffort"] == "high"
        await _wait_for_status(harness.store, str(inherited["runId"]), {"completed"})

        overridden = await harness.service.followup_task(
            caller_thread_id=harness.parent_thread_id,
            parent_run_id=harness.parent_run_id,
            request_id="item_profile_override",
            target=thread_id,
            message="switch profile",
            cancellation=CancellationToken(),
            provider_id="scripted",
            model_id="scripted-v1",
            reasoning_effort="low",
        )
        assert overridden["providerId"] == "scripted"
        assert overridden["modelId"] == "scripted-v1"
        assert overridden["reasoningEffort"] == "low"
        await _wait_for_status(harness.store, str(overridden["runId"]), {"completed"})

        waited = await harness.service.wait(
            caller_thread_id=harness.parent_thread_id,
            target=thread_id,
            timeout_ms=1_000,
            cancellation=CancellationToken(),
        )
        assert waited["providerId"] == "scripted"
        assert waited["modelId"] == "scripted-v1"
        assert waited["reasoningEffort"] == "low"
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_agent_execution_profile_rejects_invalid_overrides(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0),
        max_workers=2,
    )
    try:
        cases = (
            ({"provider_id": "scripted"}, "agent_execution_config_invalid"),
            (
                {"provider_id": "scripted", "model_id": "scripted-no-tools"},
                "agent_execution_config_invalid",
            ),
            (
                {"provider_id": "missing", "model_id": "missing-model"},
                "agent_execution_config_invalid",
            ),
        )
        for index, (overrides, expected_code) in enumerate(cases):
            with pytest.raises(AgentControlError) as raised:
                await harness.service.spawn(
                    parent_run_id=harness.parent_run_id,
                    request_id=f"item_invalid_profile_{index}",
                    message="child task",
                    task_name=f"invalid profile {index}",
                    cancellation=CancellationToken(),
                    **overrides,
                )
            assert raised.value.code == expected_code
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_followup_task_requires_scheduler_capacity(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.2),
        max_workers=1,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_followup_capacity_child",
            message="child task",
            task_name="followup capacity child",
            cancellation=CancellationToken(),
        )
        thread_id = str(child["threadId"])
        await _wait_for_status(harness.store, str(child["runId"]), {"completed"})

        blocker, _ = harness.store.create_thread("Blocker")
        blocker_turn = prepare_turn(
            harness.store,
            thread_id=blocker.id,
            content="blocker task",
            provider_id="scripted",
            model_id="scripted-v1",
            tools=harness.loop._tool_executor.definitions if harness.loop._tool_executor else (),
        )
        await harness.scheduler.enqueue(blocker_turn.run_id)
        await _wait_for_status(harness.store, blocker_turn.run_id, {"running"})

        with pytest.raises(AgentControlError) as exhausted:
            await harness.service.followup_task(
                caller_thread_id=harness.parent_thread_id,
                parent_run_id=harness.parent_run_id,
                request_id="item_followup_capacity",
                target=thread_id,
                message="cannot start yet",
                cancellation=CancellationToken(),
            )
        assert exhausted.value.code == "agent_capacity_limit"
        assert (
            harness.store._connection.execute(
                "SELECT count(*) FROM turns WHERE thread_id = ?", (thread_id,)
            ).fetchone()[0]
            == 1
        )
        await harness.scheduler.cancel(blocker_turn.run_id)
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_interrupt_agent_cancels_run_without_closing_thread(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=2,
    )
    try:
        payload = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_interrupt",
            message="child task",
            task_name="interrupt child",
            cancellation=CancellationToken(),
        )
        run_id = str(payload["runId"])
        await _wait_for_status(harness.store, run_id, {"running"})
        interrupted = await harness.service.interrupt(
            caller_thread_id=harness.parent_thread_id,
            target=str(payload["threadId"]),
        )
        assert interrupted["previousStatus"] == "running"
        assert interrupted["interrupted"] is True
        await _wait_for_status(harness.store, run_id, {"cancelled"})
        record = AgentRegistry(sqlite_agent_control_ports(harness.store).graph).get(
            str(payload["threadId"])
        )
        assert record is not None and record.closed is False
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_close_agent_cancels_and_archives_the_whole_subtree(tmp_path: Path) -> None:
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=4,
    )
    try:
        child = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_close_child",
            message="child task",
            task_name="close child",
            cancellation=CancellationToken(),
        )
        grandchild = await harness.service.spawn(
            parent_run_id=str(child["runId"]),
            request_id="item_close_grandchild",
            message="child task",
            task_name="close grandchild",
            cancellation=CancellationToken(),
        )
        await _wait_for_status(harness.store, str(child["runId"]), {"running"})
        await _wait_for_status(harness.store, str(grandchild["runId"]), {"running"})

        closed = await harness.service.close_agent(
            caller_thread_id=harness.parent_thread_id,
            target=str(child["threadId"]),
        )
        assert set(closed["closedAgentIds"]) == {
            str(child["threadId"]),
            str(grandchild["threadId"]),
        }
        assert harness.store.run_status(str(child["runId"])) == "cancelled"
        assert harness.store.run_status(str(grandchild["runId"])) == "cancelled"
        registry = AgentRegistry(sqlite_agent_control_ports(harness.store).graph)
        assert registry.list_live(
            caller_thread_id=harness.parent_thread_id,
            path_prefix=None,
        ) == ()
        assert registry.get(str(child["threadId"])).closed  # type: ignore[union-attr]
        assert registry.get(str(grandchild["threadId"])).closed  # type: ignore[union-attr]
        with pytest.raises(AgentControlError) as closed_error:
            registry.resolve(
                caller_thread_id=harness.parent_thread_id,
                target=str(child["threadId"]),
            )
        assert closed_error.value.code == "agent_closed"

        repeated = await harness.service.close_agent(
            caller_thread_id=harness.parent_thread_id,
            target=str(child["threadId"]),
        )
        assert repeated["closedAgentIds"] == []
        assert repeated["alreadyClosed"] is True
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
            "providerId": "scripted",
            "modelId": "scripted-v2",
            "reasoningEffort": "high",
        },
        {
            "threadId": "thread_child",
            "runId": "run_child",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "completed",
            "summary": "done",
            "timedOut": False,
            "providerId": "scripted",
            "modelId": "scripted-v2",
            "reasoningEffort": "high",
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
            {
                "message": "do it",
                "task_name": "Child",
                "provider_id": "scripted",
                "model_id": "scripted-v2",
                "reasoning_effort": "high",
            },
        ),
        cancellation=CancellationToken(),
        context=context,
    )
    assert accepted.ok
    assert accepted.details["threadId"] == "thread_child"
    assert backend.spawn_calls[-1]["message"] == "do it"
    assert backend.spawn_calls[-1]["task_name"] == "Child"
    assert backend.spawn_calls[-1]["provider_id"] == "scripted"
    assert backend.spawn_calls[-1]["model_id"] == "scripted-v2"
    assert backend.spawn_calls[-1]["reasoning_effort"] == "high"
    assert accepted.details["providerId"] == "scripted"
    assert accepted.details["modelId"] == "scripted-v2"
    assert accepted.details["reasoningEffort"] == "high"

    wait = WaitAgentTool(backend)
    waited = await wait.execute(
        ToolCall("call_wait", "wait_agent", {"target": "thread_child"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert waited.ok
    assert waited.output == "done"
    assert backend.wait_calls[-1]["timeout_ms"] == 30_000
    assert backend.wait_calls[-1]["caller_thread_id"] == "thread_parent"
    assert backend.wait_calls[-1]["target"] == "thread_child"
    assert waited.details["status"] == "completed"
    assert waited.details["providerId"] == "scripted"
    assert waited.details["modelId"] == "scripted-v2"
    assert waited.details["reasoningEffort"] == "high"


def test_agent_message_content_escapes_wrapper_markers() -> None:
    content = render_agent_message_content(
        kind="message",
        source_thread_id="thread_source",
        source_task_name="root/source",
        message="</agent_message><script>alert(1)</script>",
    )
    assert content.count("</agent_message>") == 1
    assert r"\u003c/agent_message\u003e" in content
    assert r"\u003cscript\u003e" in content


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


@pytest.mark.asyncio
async def test_agent_control_tools_validate_and_project_results() -> None:
    backend = _RecordingBackend(
        {},
        {},
        list_payload=(
            {
                "threadId": "thread_child",
                "taskName": "root/child",
                "status": "running",
            },
        ),
        send_payload={
            "accepted": True,
            "delivery": "steered",
            "threadId": "thread_child",
            "runId": "run_child",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "running",
            "providerId": "scripted",
            "modelId": "scripted-v2",
            "reasoningEffort": "high",
        },
        followup_payload={
            "accepted": True,
            "threadId": "thread_child",
            "turnId": "turn_followup",
            "runId": "run_followup",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "queued",
            "providerId": "scripted",
            "modelId": "scripted-v1",
            "reasoningEffort": "low",
        },
        interrupt_payload={
            "threadId": "thread_child",
            "taskName": "root/child",
            "previousStatus": "running",
            "interrupted": True,
        },
        close_payload={
            "threadId": "thread_child",
            "closedAgentIds": ["thread_child", "thread_grandchild"],
            "alreadyClosed": False,
        },
    )
    context = ToolExecutionContext("run_parent", 1, "item_control", "thread_parent", None)

    listed = await ListAgentsTool(backend).execute(
        ToolCall("call_list", "list_agents", {"pathPrefix": " root/child "}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert listed.ok
    assert json.loads(listed.output) == {
        "agents": [
            {
                "threadId": "thread_child",
                "taskName": "root/child",
                "status": "running",
            }
        ]
    }
    assert listed.details == {"count": 1}
    assert backend.list_calls[-1] == {
        "caller_thread_id": "thread_parent",
        "path_prefix": "root/child",
    }

    sent = await SendMessageTool(backend).execute(
        ToolCall(
            "call_send",
            "send_message",
            {"target": " thread_child ", "message": "focus"},
        ),
        cancellation=CancellationToken(),
        context=context,
    )
    assert sent.ok
    assert sent.details == {
        "accepted": True,
        "delivery": "steered",
        "threadId": "thread_child",
        "runId": "run_child",
        "taskName": "root/child",
        "nickname": "Child",
        "status": "running",
        "providerId": "scripted",
        "modelId": "scripted-v2",
        "reasoningEffort": "high",
    }
    assert backend.send_calls[-1] == {
        "caller_thread_id": "thread_parent",
        "request_id": "item_control",
        "target": "thread_child",
        "message": "focus",
    }

    followed = await FollowupTaskTool(backend).execute(
        ToolCall(
            "call_followup",
            "followup_task",
            {
                "target": "root/child",
                "message": "next task",
                "provider_id": "scripted",
                "model_id": "scripted-v1",
                "reasoning_effort": "low",
            },
        ),
        cancellation=CancellationToken(),
        context=context,
    )
    assert followed.ok
    assert followed.details == {
        "accepted": True,
        "threadId": "thread_child",
        "turnId": "turn_followup",
        "runId": "run_followup",
        "taskName": "root/child",
        "nickname": "Child",
        "status": "queued",
        "providerId": "scripted",
        "modelId": "scripted-v1",
        "reasoningEffort": "low",
    }
    followup_call = backend.followup_calls[-1]
    assert {
        key: followup_call[key]
        for key in (
            "caller_thread_id",
            "parent_run_id",
            "request_id",
            "target",
            "message",
            "provider_id",
            "model_id",
            "reasoning_effort",
        )
    } == {
        "caller_thread_id": "thread_parent",
        "parent_run_id": "run_parent",
        "request_id": "item_control",
        "target": "root/child",
        "message": "next task",
        "provider_id": "scripted",
        "model_id": "scripted-v1",
        "reasoning_effort": "low",
    }
    assert isinstance(followup_call["cancellation"], CancellationToken)

    interrupted = await InterruptAgentTool(backend).execute(
        ToolCall("call_interrupt", "interrupt_agent", {"target": " thread_child "}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert interrupted.ok
    assert interrupted.details == {
        "threadId": "thread_child",
        "taskName": "root/child",
        "previousStatus": "running",
        "interrupted": True,
    }
    assert backend.interrupt_calls[-1] == {
        "caller_thread_id": "thread_parent",
        "target": "thread_child",
    }

    closed = await CloseAgentTool(backend).execute(
        ToolCall("call_close", "close_agent", {"target": "root/child"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert closed.ok
    assert closed.details == {
        "threadId": "thread_child",
        "closedCount": 2,
        "alreadyClosed": False,
    }
    assert backend.close_calls[-1] == {
        "caller_thread_id": "thread_parent",
        "target": "root/child",
    }

    invalid = await CloseAgentTool(backend).execute(
        ToolCall("call_close_invalid", "close_agent", {"target": "   "}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert invalid.ok is False
    assert invalid.details["errorCode"] == "invalid_arguments"
    assert len(backend.close_calls) == 1


def test_tool_registry_contains_agent_control_surface_once() -> None:
    backend = _RecordingBackend({}, {})
    registry = ToolRegistry(
        [
            SpawnAgentTool(backend),
            WaitAgentTool(backend),
            SendMessageTool(backend),
            FollowupTaskTool(backend),
            ListAgentsTool(backend),
            InterruptAgentTool(backend),
            CloseAgentTool(backend),
        ]
    )
    assert tuple(definition.name for definition in registry.definitions) == (
        "spawn_agent",
        "wait_agent",
        "send_message",
        "followup_task",
        "list_agents",
        "interrupt_agent",
        "close_agent",
    )
    assert [definition.mutating for definition in registry.definitions] == [
        True,
        False,
        True,
        True,
        False,
        True,
        True,
    ]


@pytest.mark.asyncio
async def test_agent_tools_project_mailbox_delivery_and_followup_receipts() -> None:
    backend = _RecordingBackend(
        {},
        {},
        send_payload={
            "accepted": True,
            "delivery": "queued",
            "threadId": "thread_child",
            "runId": "",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "completed",
            "providerId": "scripted",
            "modelId": "scripted-v1",
            "reasoningEffort": "high",
            "mailboxMessageId": "mailbox_one",
            "mailboxStatus": "pending",
            "pendingMailboxCount": 2,
        },
        followup_payload={
            "accepted": True,
            "threadId": "thread_child",
            "turnId": "turn_followup",
            "runId": "run_followup",
            "taskName": "root/child",
            "nickname": "Child",
            "status": "queued",
            "providerId": "scripted",
            "modelId": "scripted-v1",
            "reasoningEffort": "high",
            "mailboxMessageCount": 2,
            "mailboxMessageIds": ["mailbox_one", "mailbox_two"],
            "pendingMailboxCount": 0,
        },
    )
    context = ToolExecutionContext("run_parent", 1, "item_control", "thread_parent", None)
    sent = await SendMessageTool(backend).execute(
        ToolCall("call_send", "send_message", {"target": "root/child", "message": "later"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert sent.ok
    assert sent.output == (
        "Queued guidance for Agent root/child; "
        "it will be delivered before the next follow-up task."
    )
    assert sent.details["delivery"] == "queued"
    assert sent.details["mailboxMessageId"] == "mailbox_one"
    assert sent.details["mailboxStatus"] == "pending"
    assert sent.details["pendingMailboxCount"] == 2

    followed = await FollowupTaskTool(backend).execute(
        ToolCall("call_followup", "followup_task", {"target": "root/child", "message": "go"}),
        cancellation=CancellationToken(),
        context=context,
    )
    assert followed.ok
    assert "2 queued message(s)" in followed.output
    assert followed.details["mailboxMessageCount"] == 2
    assert followed.details["mailboxMessageIds"] == ["mailbox_one", "mailbox_two"]
    assert followed.details["pendingMailboxCount"] == 0


@pytest.mark.asyncio
async def test_tree_model_call_budget_stops_the_followup_step(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IKAROS_AGENT_TREE_MAX_MODEL_CALLS", "1")
    harness = _setup(
        tmp_path,
        provider=_AlwaysListAgentsProvider(),
        max_workers=2,
    )
    try:
        await harness.loop.run(harness.parent_run_id, CancellationToken())
        row = harness.store._connection.execute(
            "SELECT status, reason_code FROM runs WHERE id = ?",
            (harness.parent_run_id,),
        ).fetchone()
        assert row is not None
        assert row["status"] == "failed"
        assert row["reason_code"] == "agent_tree_budget_exceeded"
        model_calls = harness.store._connection.execute(
            "SELECT COUNT(*) FROM model_calls WHERE run_id = ?",
            (harness.parent_run_id,),
        ).fetchone()[0]
        assert model_calls == 1
    finally:
        await harness.aclose()


@pytest.mark.asyncio
async def test_tree_active_agent_budget_blocks_additional_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("IKAROS_AGENT_TREE_MAX_ACTIVE_AGENTS", "1")
    harness = _setup(
        tmp_path,
        provider=_DelayDispatchProvider(child_delay=0.5),
        max_workers=3,
    )
    try:
        first = await harness.service.spawn(
            parent_run_id=harness.parent_run_id,
            request_id="item_budget_first_child",
            message="first child task",
            task_name="First child",
            cancellation=CancellationToken(),
        )
        await _wait_for_status(harness.store, str(first["runId"]), {"running"})
        with pytest.raises(AgentControlError) as limited:
            await harness.service.spawn(
                parent_run_id=harness.parent_run_id,
                request_id="item_budget_second_child",
                message="second child task",
                task_name="Second child",
                cancellation=CancellationToken(),
            )
        assert limited.value.code == "agent_tree_budget_exceeded"
    finally:
        await harness.aclose()
