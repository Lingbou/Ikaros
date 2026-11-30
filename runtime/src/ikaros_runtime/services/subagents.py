"""Spawn and observe child Agent Threads from inside a parent Run."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from ..agent_constants import AGENT_TASK_NAME_MAX_CHARS, MAX_WAIT_AGENT_TIMEOUT_MS
from ..agent_identity import AgentIdentity
from ..cancellation import CancellationToken
from ..domain import JsonObject
from ..run_input import RunConfig
from ..storage.store import SqliteRuntimeStore

EnqueueRun = Callable[[str], Awaitable[None]]
PublishEvent = Callable[[Any], Awaitable[None]]

SUBAGENT_MAX_DEPTH_ENV = "IKAROS_SUBAGENT_MAX_DEPTH"
DEFAULT_SUBAGENT_MAX_DEPTH = 2
MIN_SUBAGENT_MAX_DEPTH = 1
MAX_SUBAGENT_MAX_DEPTH = 8
SUBAGENT_MAX_ACTIVE_PER_RUN = 4

def subagent_depth_limit(environment: Mapping[str, str] | None = None) -> int:
    """Read and validate the configured nesting limit for child Runs."""

    source = os.environ if environment is None else environment
    raw = source.get(SUBAGENT_MAX_DEPTH_ENV)
    if raw is None:
        return DEFAULT_SUBAGENT_MAX_DEPTH
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(
            f"{SUBAGENT_MAX_DEPTH_ENV} must be an integer between "
            f"{MIN_SUBAGENT_MAX_DEPTH} and {MAX_SUBAGENT_MAX_DEPTH}"
        ) from None
    if not MIN_SUBAGENT_MAX_DEPTH <= value <= MAX_SUBAGENT_MAX_DEPTH:
        raise ValueError(
            f"{SUBAGENT_MAX_DEPTH_ENV} must be an integer between "
            f"{MIN_SUBAGENT_MAX_DEPTH} and {MAX_SUBAGENT_MAX_DEPTH}"
        )
    return value


def _agent_slug(value: str) -> str:
    """Short stable segment for an agent path; falls back when the title has no ASCII."""

    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:40]
    return slug or "agent"


class SubagentError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class SubagentService:
    """Create child Threads and expose their scheduler-backed Run status.

    Spawn acceptance is immediate. Once accepted, a child Run is owned by the
    Runtime scheduler and survives normal or cancelled completion of the parent
    Run. Explicit Agent lifecycle tools will own interruption in a later phase.
    """

    def __init__(
        self,
        *,
        store: SqliteRuntimeStore,
        publish: PublishEvent,
        enqueue: EnqueueRun | None = None,
        max_depth: int | None = None,
        max_active_per_run: int = SUBAGENT_MAX_ACTIVE_PER_RUN,
    ) -> None:
        resolved_depth = subagent_depth_limit() if max_depth is None else max_depth
        if (
            isinstance(resolved_depth, bool)
            or not isinstance(resolved_depth, int)
            or not MIN_SUBAGENT_MAX_DEPTH <= resolved_depth <= MAX_SUBAGENT_MAX_DEPTH
        ):
            raise ValueError(
                f"max_depth must be an integer between "
                f"{MIN_SUBAGENT_MAX_DEPTH} and {MAX_SUBAGENT_MAX_DEPTH}"
            )
        if (
            isinstance(max_active_per_run, bool)
            or not isinstance(max_active_per_run, int)
            or max_active_per_run < 1
        ):
            raise ValueError("max_active_per_run must be a positive integer")
        self._store = store
        self._publish = publish
        self._enqueue = enqueue
        self._max_depth = resolved_depth
        self._max_active_per_run = max_active_per_run
        self._active_by_parent: dict[str, set[str]] = {}
        self._parent_by_run: dict[str, str] = {}
        self._run_by_thread: dict[str, str] = {}
        self._wait_events: dict[str, asyncio.Event] = {}

    @property
    def max_depth(self) -> int:
        return self._max_depth

    def depth(self, run_id: str) -> int:
        thread_id = self._store.get_run(run_id).thread_id
        identity = self._store.agent_identity(thread_id)
        return identity.depth if identity is not None else 0

    def read_thread(self, **kwargs: Any) -> JsonObject:
        """Read a Thread and annotate its active child Run when one exists."""

        payload = self._store.read_thread_slice(**kwargs)
        thread = payload.get("thread")
        if not isinstance(thread, dict):
            return payload
        thread_id = thread.get("id")
        if not isinstance(thread_id, str):
            return payload
        run_id = self._run_by_thread.get(thread_id)
        if run_id is None:
            try:
                run_id = self._store.latest_run_id_for_thread(thread_id)
            except LookupError:
                return payload
        status = self._store.run_status(run_id)
        if status not in {"queued", "running"}:
            return payload
        annotated: JsonObject = dict(payload)
        annotated_thread: JsonObject = dict(thread)
        annotated_thread["activeRun"] = {"id": run_id, "status": status}
        annotated_thread["notice"] = (
            f"Thread has an active Run {run_id} (status: {status}); only settled "
            "Items are visible. Read again after the Run settles or call wait_agent."
        )
        annotated["thread"] = annotated_thread
        return annotated

    async def notify_run_terminal(self, run_id: str, status: str) -> None:
        """Persist and publish one completion notice before releasing bookkeeping."""

        try:
            event = self._store.record_agent_notice(
                run_id,
                status,
                parent_run_id=self._parent_by_run.get(run_id),
            )
            wait_event = self._wait_events.get(run_id)
            if wait_event is not None:
                wait_event.set()
            if event is not None:
                await self._publish(event)
        finally:
            self._release_run(run_id)

    async def spawn(
        self,
        *,
        parent_run_id: str,
        request_id: str,
        message: str,
        task_name: str,
        cancellation: CancellationToken,
    ) -> JsonObject:
        cancellation.raise_if_cancelled()
        if not message.strip():
            raise SubagentError("invalid_arguments", "message must be non-empty")
        if not task_name.strip() or len(task_name) > AGENT_TASK_NAME_MAX_CHARS:
            raise SubagentError("invalid_arguments", "task_name is invalid")
        parent_config = self._store.get_run_config(parent_run_id)
        parent_identity = self._store.agent_identity(parent_config.thread_id)
        parent_depth = parent_identity.depth if parent_identity is not None else 0
        if parent_depth >= self._max_depth:
            raise SubagentError(
                "subagent_depth_limit",
                (
                    f"Subagent depth limit reached (max {self._max_depth}); "
                    f"this Run is already at depth {parent_depth}."
                ),
            )
        child_title = task_name.strip()
        child_depth = parent_depth + 1
        identity = self._child_identity(
            parent_thread_id=parent_config.thread_id,
            task_name=child_title,
            depth=child_depth,
        )
        cancellation.raise_if_cancelled()
        return await self._spawn_non_blocking(
            parent_run_id=parent_run_id,
            request_id=request_id,
            message=message,
            child_title=child_title,
            child_depth=child_depth,
            parent_config=parent_config,
            identity=identity,
        )

    async def wait(
        self,
        *,
        thread_id: str,
        timeout_ms: int,
        cancellation: CancellationToken,
    ) -> JsonObject:
        cancellation.raise_if_cancelled()
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms < 1:
            raise SubagentError("invalid_timeout", "timeoutMs must be a positive integer")
        if timeout_ms > MAX_WAIT_AGENT_TIMEOUT_MS:
            raise SubagentError(
                "invalid_timeout",
                f"timeoutMs must not exceed {MAX_WAIT_AGENT_TIMEOUT_MS}",
            )
        run_id = self._run_by_thread.get(thread_id)
        if run_id is None:
            run_id = self._store.latest_run_id_for_thread(thread_id)
        status = self._store.run_status(run_id)
        if status in {"completed", "failed", "cancelled"}:
            return self._payload(thread_id, run_id, timed_out=False)
        wait_event = self._wait_events.setdefault(run_id, asyncio.Event())
        notification = asyncio.create_task(wait_event.wait())
        cancel_wait = asyncio.create_task(cancellation.wait())
        try:
            await asyncio.wait(
                {notification, cancel_wait},
                timeout=timeout_ms / 1000,
                return_when=asyncio.FIRST_COMPLETED,
            )
            cancellation.raise_if_cancelled()
            status = self._store.run_status(run_id)
            return self._payload(
                thread_id,
                run_id,
                timed_out=status not in {"completed", "failed", "cancelled"},
            )
        finally:
            notification.cancel()
            cancel_wait.cancel()
            await asyncio.gather(notification, cancel_wait, return_exceptions=True)

    def close(self) -> None:
        """Drop in-memory waiters during Runtime shutdown."""

        for event in self._wait_events.values():
            event.set()
        self._wait_events.clear()
        self._active_by_parent.clear()
        self._parent_by_run.clear()
        self._run_by_thread.clear()

    def _child_identity(
        self,
        *,
        parent_thread_id: str,
        task_name: str,
        depth: int,
    ) -> AgentIdentity:
        parent = self._store.agent_identity(parent_thread_id)
        parent_path = parent.path if parent is not None else "root"
        return AgentIdentity(
            parent_thread_id=parent_thread_id,
            path=f"{parent_path}/{_agent_slug(task_name)}",
            depth=depth,
            role="worker",
            nickname=task_name,
        )

    async def _spawn_non_blocking(
        self,
        *,
        parent_run_id: str,
        request_id: str,
        message: str,
        child_title: str,
        child_depth: int,
        parent_config: RunConfig,
        identity: AgentIdentity,
    ) -> JsonObject:
        self._prune_active(parent_run_id)
        active = self._active_by_parent.get(parent_run_id, set())
        if len(active) >= self._max_active_per_run:
            raise SubagentError(
                "subagent_concurrency_limit",
                f"Run already has {len(active)} live child Agents "
                f"(max {self._max_active_per_run}); wait for one to settle first.",
            )
        if self._enqueue is None:
            raise SubagentError(
                "subagent_unavailable",
                "Child Agents require a running Runtime scheduler.",
            )
        thread, created_event, created = self._store.create_thread_once(
            child_title,
            f"subagent-thread:{request_id}",
            workspace=parent_config.workspace,
            origin="agent",
            agent=identity,
        )
        if created:
            await self._publish(created_event)
        prepared = self._store.prepare_turn(
            thread_id=thread.id,
            branch_id=thread.default_branch_id,
            content=message,
            run_config_template=parent_config.template,
            client_request_id=f"subagent-turn:{request_id}",
        )
        if prepared.newly_created:
            for event in prepared.initial_events:
                await self._publish(event)
            self._register_child(parent_run_id, thread.id, prepared.run_id)
            self._wait_events[prepared.run_id] = asyncio.Event()
            try:
                await self._enqueue(prepared.run_id)
            except Exception as error:
                self._release_run(prepared.run_id)
                raise SubagentError(
                    "subagent_unavailable",
                    f"Failed to enqueue child Agent Run: {error}",
                ) from error
        return self._payload(thread.id, prepared.run_id, timed_out=False)

    def _payload(self, thread_id: str, run_id: str, *, timed_out: bool) -> JsonObject:
        identity = self._store.agent_identity(thread_id)
        return {
            "threadId": thread_id,
            "runId": run_id,
            "taskName": identity.path if identity is not None else "",
            "nickname": identity.nickname if identity is not None else None,
            "status": self._store.run_status(run_id),
            "summary": self._store.final_assistant_message_for_run(run_id) or "",
            "timedOut": timed_out,
        }

    def _register_child(
        self,
        parent_run_id: str,
        thread_id: str,
        run_id: str,
    ) -> None:
        self._parent_by_run[run_id] = parent_run_id
        self._run_by_thread[thread_id] = run_id
        self._active_by_parent.setdefault(parent_run_id, set()).add(run_id)

    def _prune_active(self, parent_run_id: str) -> None:
        active = self._active_by_parent.get(parent_run_id)
        if not active:
            return
        for run_id in tuple(active):
            try:
                status = self._store.run_status(run_id)
            except LookupError:
                status = "failed"
            if status not in {"queued", "running"}:
                self._release_run(run_id)

    def _release_run(self, run_id: str) -> None:
        for thread_id, mapped_run_id in tuple(self._run_by_thread.items()):
            if mapped_run_id == run_id:
                self._run_by_thread.pop(thread_id, None)
        parent_run_id = self._parent_by_run.pop(run_id, None)
        if parent_run_id is not None:
            active = self._active_by_parent.get(parent_run_id)
            if active is not None:
                active.discard(run_id)
                if not active:
                    self._active_by_parent.pop(parent_run_id, None)
        self._wait_events.pop(run_id, None)


__all__ = [
    "DEFAULT_SUBAGENT_MAX_DEPTH",
    "MAX_SUBAGENT_MAX_DEPTH",
    "MAX_WAIT_AGENT_TIMEOUT_MS",
    "MIN_SUBAGENT_MAX_DEPTH",
    "SUBAGENT_MAX_ACTIVE_PER_RUN",
    "SUBAGENT_MAX_DEPTH_ENV",
    "SubagentError",
    "SubagentService",
    "subagent_depth_limit",
]
