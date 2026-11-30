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
from ikaros_runtime.cancellation import CancellationToken
from ikaros_runtime.domain import JournalEvent, JsonObject
from ikaros_runtime.providers.base import (
    ProviderEvent,
    ProviderRequest,
    ResponseCompleted,
    TextDelta,
    ToolCallCompleted,
)
from ikaros_runtime.services.threads import ThreadService
from ikaros_runtime.storage import SqliteRuntimeStore
from ikaros_runtime.storage.context_history import select_context_revision
from ikaros_runtime.tools import (
    CloseAgentTool,
    FullAccessPolicy,
    InterruptAgentTool,
    ListAgentsTool,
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
        interrupt_payload: JsonObject | None = None,
        close_payload: JsonObject | None = None,
    ) -> None:
        self.spawn_payload = spawn_payload
        self.wait_payload = wait_payload
        self.list_payload = list_payload
        self.interrupt_payload = interrupt_payload or {}
        self.close_payload = close_payload or {}
        self.spawn_calls: list[dict[str, object]] = []
        self.wait_calls: list[dict[str, object]] = []
        self.list_calls: list[dict[str, object]] = []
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

    threads = ThreadService(store, lambda _value: None)
    service = AgentControlService(
        store=store,
        publish=publish,
        enqueue=enqueue,
        reserve_capacity=reserve_capacity,
        cancel_run=cancel_run,
        threads=threads,
        max_depth=max_depth,
        max_active_per_run=max_active_per_run,
    )
    executor = ToolExecutor(
        ToolRegistry(
            [
                SpawnAgentTool(service),
                WaitAgentTool(service),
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

        registry = AgentRegistry(harness.store)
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
        registry = AgentRegistry(reopened)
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
        record = AgentRegistry(harness.store).get(str(payload["threadId"]))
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
        registry = AgentRegistry(harness.store)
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
            ListAgentsTool(backend),
            InterruptAgentTool(backend),
            CloseAgentTool(backend),
        ]
    )
    assert tuple(definition.name for definition in registry.definitions) == (
        "spawn_agent",
        "wait_agent",
        "list_agents",
        "interrupt_agent",
        "close_agent",
    )
    assert [definition.mutating for definition in registry.definitions] == [
        True,
        False,
        False,
        True,
        True,
    ]
