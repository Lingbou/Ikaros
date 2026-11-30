"""Agent lifecycle orchestration over persisted Thread and Run projections."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from typing import Any, Protocol

from ..agent.scheduler import AgentCapacityError, AgentCapacityLease
from ..agent_communication import AgentMessageKind, render_agent_message_content
from ..agent_constants import AGENT_TASK_NAME_MAX_CHARS, MAX_WAIT_AGENT_TIMEOUT_MS
from ..agent_identity import AgentIdentity, AgentThreadSnapshot
from ..agent_notice import AGENT_NOTICE_STATUSES
from ..cancellation import CancellationToken
from ..domain import CommandOutcome, JournalEvent, JsonObject, PreparedTurn
from ..errors import AgentTreeBudgetExceededError
from ..run_input import ProviderExecutionSnapshot, RunConfig, RunConfigTemplate
from ..storage.agent_mailbox import AgentMailboxMessage
from .models import AgentControlError
from .ports import AgentControlPorts
from .registry import AgentRegistry

EnqueueRun = Callable[[str, AgentCapacityLease], Awaitable[None]]
PublishEvent = Callable[[Any], Awaitable[None]]
ReserveCapacity = Callable[[], AgentCapacityLease]
CancelRun = Callable[[str], Awaitable[bool]]
SteerRun = Callable[[str, str, str], Awaitable[bool]]
ResolveExecution = Callable[[str, str, str | None], ProviderExecutionSnapshot]

AGENT_MAX_DEPTH_ENV = "IKAROS_SUBAGENT_MAX_DEPTH"
DEFAULT_AGENT_MAX_DEPTH = 2
MIN_AGENT_MAX_DEPTH = 1
MAX_AGENT_MAX_DEPTH = 8
AGENT_MAX_ACTIVE_PER_RUN = 4
DEFAULT_CLOSE_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True, slots=True)
class _ExecutionSelection:
    template: RunConfigTemplate

    @property
    def provider(self) -> ProviderExecutionSnapshot:
        return self.template.provider


class ThreadArchiver(Protocol):
    def archive(self, params: dict[str, Any]) -> CommandOutcome: ...
    def unarchive(self, params: dict[str, Any]) -> CommandOutcome: ...


def agent_depth_limit(environment: Mapping[str, str] | None = None) -> int:
    """Read and validate the configured nesting limit for child Runs."""

    source = os.environ if environment is None else environment
    raw = source.get(AGENT_MAX_DEPTH_ENV)
    if raw is None:
        return DEFAULT_AGENT_MAX_DEPTH
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(
            f"{AGENT_MAX_DEPTH_ENV} must be an integer between "
            f"{MIN_AGENT_MAX_DEPTH} and {MAX_AGENT_MAX_DEPTH}"
        ) from None
    if not MIN_AGENT_MAX_DEPTH <= value <= MAX_AGENT_MAX_DEPTH:
        raise ValueError(
            f"{AGENT_MAX_DEPTH_ENV} must be an integer between "
            f"{MIN_AGENT_MAX_DEPTH} and {MAX_AGENT_MAX_DEPTH}"
        )
    return value


def _agent_slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:40]
    return slug or "agent"


class AgentControlService:
    """Own spawn, status, wait, interrupt, and close for one Agent tree."""

    def __init__(
        self,
        *,
        ports: AgentControlPorts,
        publish: PublishEvent,
        enqueue: EnqueueRun,
        reserve_capacity: ReserveCapacity,
        cancel_run: CancelRun,
        steer_run: SteerRun,
        resolve_execution: ResolveExecution,
        threads: ThreadArchiver,
        registry: AgentRegistry | None = None,
        max_depth: int | None = None,
        max_active_per_run: int = AGENT_MAX_ACTIVE_PER_RUN,
        close_timeout_seconds: float = DEFAULT_CLOSE_TIMEOUT_SECONDS,
    ) -> None:
        resolved_depth = agent_depth_limit() if max_depth is None else max_depth
        if (
            isinstance(resolved_depth, bool)
            or not isinstance(resolved_depth, int)
            or not MIN_AGENT_MAX_DEPTH <= resolved_depth <= MAX_AGENT_MAX_DEPTH
        ):
            raise ValueError(
                f"max_depth must be an integer between "
                f"{MIN_AGENT_MAX_DEPTH} and {MAX_AGENT_MAX_DEPTH}"
            )
        if (
            isinstance(max_active_per_run, bool)
            or not isinstance(max_active_per_run, int)
            or max_active_per_run < 1
        ):
            raise ValueError("max_active_per_run must be a positive integer")
        if close_timeout_seconds <= 0:
            raise ValueError("close_timeout_seconds must be positive")
        self._ports = ports
        self._registry = registry or AgentRegistry(ports.graph)
        self._publish = publish
        self._enqueue = enqueue
        self._reserve_capacity = reserve_capacity
        self._cancel_run = cancel_run
        self._steer_run = steer_run
        self._resolve_execution = resolve_execution
        self._threads = threads
        self._max_depth = resolved_depth
        self._max_active_per_run = max_active_per_run
        self._close_timeout_seconds = close_timeout_seconds
        self._start_lock = asyncio.Lock()
        self._terminal_events: dict[str, asyncio.Event] = {}

    @property
    def max_depth(self) -> int:
        return self._max_depth

    def depth(self, run_id: str) -> int:
        thread_id = self._ports.runs.get_run(run_id).thread_id
        identity = self._ports.graph.agent_identity(thread_id)
        return identity.depth if identity is not None else 0

    def read_thread(self, **kwargs: Any) -> JsonObject:
        payload = self._ports.threads.read_thread_slice(**kwargs)
        thread = payload.get("thread")
        if not isinstance(thread, dict):
            return payload
        thread_id = thread.get("id")
        if not isinstance(thread_id, str):
            return payload
        record = self._registry.get(thread_id)
        if record is None or record.latest_run_status not in {"queued", "running"}:
            return payload
        annotated: JsonObject = dict(payload)
        annotated_thread: JsonObject = dict(thread)
        annotated_thread["activeRun"] = {
            "id": record.latest_run_id,
            "status": record.latest_run_status,
        }
        annotated_thread["notice"] = (
            f"Thread has an active Run {record.latest_run_id} "
            f"(status: {record.latest_run_status}); use wait_agent or read again later."
        )
        annotated["thread"] = annotated_thread
        return annotated

    async def notify_run_terminal(self, run_id: str, status: str) -> None:
        if status not in AGENT_NOTICE_STATUSES:
            raise ValueError("Agent notice status is invalid")
        try:
            event = self._ports.runs.record_agent_notice(
                run_id,
                status,
                parent_run_id=self._ports.runs.agent_parent_run_id_for_child_run(run_id),
            )
            wait_event = self._terminal_events.get(run_id)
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
        provider_id: str | None = None,
        model_id: str | None = None,
        reasoning_effort: str | None = None,
    ) -> JsonObject:
        cancellation.raise_if_cancelled()
        async with self._start_lock:
            cancellation.raise_if_cancelled()
            return await self._spawn_locked(
                parent_run_id=parent_run_id,
                request_id=request_id,
                message=message,
                task_name=task_name,
                cancellation=cancellation,
                provider_id=provider_id,
                model_id=model_id,
                reasoning_effort=reasoning_effort,
            )

    async def _spawn_locked(
        self,
        *,
        parent_run_id: str,
        request_id: str,
        message: str,
        task_name: str,
        cancellation: CancellationToken,
        provider_id: str | None,
        model_id: str | None,
        reasoning_effort: str | None,
    ) -> JsonObject:
        if not message.strip():
            raise AgentControlError("invalid_arguments", "message must be non-empty")
        if not task_name.strip() or len(task_name) > AGENT_TASK_NAME_MAX_CHARS:
            raise AgentControlError("invalid_arguments", "task_name is invalid")
        if (provider_id is None) != (model_id is None):
            raise AgentControlError(
                "agent_execution_config_invalid",
                "provider_id and model_id must be provided together",
            )
        parent_config = self._ports.runs.get_run_config(parent_run_id)
        child_title = task_name.strip()
        request_key = f"subagent-thread:{request_id}"
        existing = self._registry.get_by_client_request_id(request_key)
        if existing is not None:
            profile_conflict = (
                provider_id is not None
                and (
                    provider_id.strip() != existing.provider_id
                    or (model_id or "").strip() != existing.model_id
                )
            ) or (
                reasoning_effort is not None
                and reasoning_effort.strip() != existing.reasoning_effort
            )
            if (
                existing.parent_thread_id != parent_config.thread_id
                or existing.nickname != child_title
                or (existing.latest_run_id is not None and profile_conflict)
            ):
                raise AgentControlError(
                    "agent_request_conflict",
                    "Spawn request ID was already used for a different child Agent",
                )
            if existing.latest_run_id is not None:
                return self._payload(existing, timed_out=False)

        self._assert_agent_tree_budget(parent_run_id, phase="spawn")
        selection = self._execution_selection(
            base_config=parent_config,
            provider_id=provider_id,
            model_id=model_id,
            reasoning_effort=reasoning_effort,
            require_tools=True,
            refresh=True,
        )
        parent_identity = self._ports.graph.agent_identity(parent_config.thread_id)
        parent_depth = parent_identity.depth if parent_identity is not None else 0
        if existing is None and parent_depth >= self._max_depth:
            raise AgentControlError(
                "agent_depth_limit",
                f"Agent depth limit reached (max {self._max_depth}); "
                f"this Run is already at depth {parent_depth}.",
            )
        child_depth = parent_depth + 1
        try:
            capacity = self._reserve_capacity()
        except AgentCapacityError as error:
            raise AgentControlError("agent_capacity_limit", str(error)) from error
        try:
            return await self._spawn_non_blocking(
                parent_run_id=parent_run_id,
                request_id=request_id,
                message=message,
                child_title=child_title,
                child_depth=child_depth,
                parent_config=parent_config,
                selection=selection,
                existing=existing,
                capacity=capacity,
                cancellation=cancellation,
            )
        except BaseException:
            capacity.release()
            raise

    async def send_message(
        self,
        *,
        caller_thread_id: str,
        request_id: str,
        target: str,
        message: str,
    ) -> JsonObject:
        async with self._start_lock:
            return await self._send_message_locked(
                caller_thread_id=caller_thread_id,
                request_id=request_id,
                target=target,
                message=message,
            )

    async def _send_message_locked(
        self,
        *,
        caller_thread_id: str,
        request_id: str,
        target: str,
        message: str,
    ) -> JsonObject:
        if not message.strip():
            raise AgentControlError("invalid_arguments", "message must be non-empty")
        record = self._registry.resolve(
            caller_thread_id=caller_thread_id,
            target=target,
            include_closed=True,
        )
        source_task_name, content = self._communication(
            caller_thread_id=caller_thread_id,
            kind="message",
            message=message,
        )
        client_request_id = f"agent-message:{request_id}:{record.thread_id}"

        mailbox_existing = self._ports.mailbox.agent_mailbox_message_by_client_request_id(
            client_request_id
        )
        if mailbox_existing is not None:
            queued, _event, pending_count = self._queue_agent_message(
                record=record,
                source_thread_id=caller_thread_id,
                source_task_name=source_task_name,
                content=content,
                client_request_id=client_request_id,
            )
            return self._message_payload(
                record,
                run_id=record.latest_run_id or "",
                delivery="queued",
                mailbox_message_id=queued.message_id,
                mailbox_status=queued.status,
                pending_mailbox_count=pending_count,
            )

        steer_existing = self._ports.runs.find_steer_item_by_client_request_id(
            client_request_id
        )
        if steer_existing is not None:
            existing, existing_thread_id = steer_existing
            if (
                existing_thread_id != record.thread_id
                or existing["content"] != content
            ):
                raise AgentControlError(
                    "agent_request_conflict",
                    "Message request ID was already used with different parameters",
                )
            return self._message_payload(
                record,
                run_id=str(existing["runId"]),
                delivery="steered",
            )

        if (
            not record.closed
            and record.latest_run_id is not None
            and record.latest_run_status in {"queued", "running"}
        ):
            accepted = await self._steer_run(
                record.latest_run_id,
                content,
                client_request_id,
            )
            if accepted:
                return self._message_payload(
                    record,
                    run_id=record.latest_run_id,
                    delivery="steered",
                )

        queued, event, pending_count = self._queue_agent_message(
            record=record,
            source_thread_id=caller_thread_id,
            source_task_name=source_task_name,
            content=content,
            client_request_id=client_request_id,
        )
        if event is not None:
            await self._publish(event)
        return self._message_payload(
            record,
            run_id=record.latest_run_id or "",
            delivery="queued",
            mailbox_message_id=queued.message_id,
            mailbox_status=queued.status,
            pending_mailbox_count=pending_count,
        )

    def _queue_agent_message(
        self,
        *,
        record: AgentThreadSnapshot,
        source_thread_id: str,
        source_task_name: str,
        content: str,
        client_request_id: str,
    ) -> tuple[AgentMailboxMessage, JournalEvent | None, int]:
        try:
            return self._ports.mailbox.queue_agent_message(
                target_thread_id=record.thread_id,
                source_thread_id=source_thread_id,
                source_task_name=source_task_name,
                content=content,
                client_request_id=client_request_id,
            )
        except ValueError as error:
            raise AgentControlError("agent_request_conflict", str(error)) from error

    async def followup_task(
        self,
        *,
        caller_thread_id: str,
        parent_run_id: str,
        request_id: str,
        target: str,
        message: str,
        cancellation: CancellationToken,
        provider_id: str | None = None,
        model_id: str | None = None,
        reasoning_effort: str | None = None,
    ) -> JsonObject:
        cancellation.raise_if_cancelled()
        async with self._start_lock:
            cancellation.raise_if_cancelled()
            return await self._followup_task_locked(
                caller_thread_id=caller_thread_id,
                parent_run_id=parent_run_id,
                request_id=request_id,
                target=target,
                message=message,
                cancellation=cancellation,
                provider_id=provider_id,
                model_id=model_id,
                reasoning_effort=reasoning_effort,
            )

    async def _followup_task_locked(
        self,
        *,
        caller_thread_id: str,
        parent_run_id: str,
        request_id: str,
        target: str,
        message: str,
        cancellation: CancellationToken,
        provider_id: str | None,
        model_id: str | None,
        reasoning_effort: str | None,
    ) -> JsonObject:
        if not message.strip():
            raise AgentControlError("invalid_arguments", "message must be non-empty")
        record = self._registry.resolve(
            caller_thread_id=caller_thread_id,
            target=target,
            include_closed=True,
        )
        source_task_name, task_content = self._communication(
            caller_thread_id=caller_thread_id,
            kind="task",
            message=message,
        )
        client_request_id = f"agent-followup:{request_id}:{record.thread_id}"
        existing_request = self._ports.runs.find_turn_request_by_client_request_id(
            client_request_id
        )
        if existing_request is not None:
            existing, user_data = existing_request
            metadata = user_data.get("agentFollowup")
            expected_metadata = {
                "sourceThreadId": caller_thread_id,
                "targetThreadId": record.thread_id,
                "taskContent": task_content,
                "requestedProviderId": provider_id,
                "requestedModelId": model_id,
                "requestedReasoningEffort": reasoning_effort,
            }
            if (
                existing.thread_id != record.thread_id
                or not isinstance(metadata, dict)
                or any(metadata.get(key) != value for key, value in expected_metadata.items())
            ):
                raise AgentControlError(
                    "agent_request_conflict",
                    "Follow-up request ID was already used with different parameters",
                )
            raw_message_ids = user_data.get("agentMailboxMessageIds", [])
            if (
                not isinstance(raw_message_ids, list)
                or any(
                    not isinstance(message_id, str) or not message_id
                    for message_id in raw_message_ids
                )
            ):
                raise AgentControlError(
                    "agent_request_conflict",
                    "Follow-up request mailbox metadata is invalid",
                )
            return self._followup_payload(
                existing,
                record,
                mailbox_message_ids=tuple(raw_message_ids),
            )

        parent_config = self._ports.runs.get_run_config(parent_run_id)
        base_config = parent_config
        if record.latest_run_id is not None:
            with suppress(LookupError):
                base_config = self._ports.runs.get_run_config(record.latest_run_id)
        selection = self._execution_selection(
            base_config=base_config,
            provider_id=provider_id,
            model_id=model_id,
            reasoning_effort=reasoning_effort,
            require_tools=True,
            refresh=True,
        )
        if self._ports.runs.thread_has_active_run(record.thread_id):
            raise AgentControlError(
                "agent_busy",
                "Agent already has an active Run; use send_message for guidance "
                "or wait for it to settle before starting a follow-up task",
            )
        self._assert_agent_tree_budget(parent_run_id, phase="followup")
        try:
            capacity = self._reserve_capacity()
        except AgentCapacityError as error:
            raise AgentControlError("agent_capacity_limit", str(error)) from error
        try:
            if record.closed:
                outcome = self._threads.unarchive({"threadId": record.thread_id})
                for event in outcome.events_after_ack:
                    await self._publish(event)
            mailbox_messages = self._ports.mailbox.pending_agent_mailbox_messages(record.thread_id)
            mailbox_message_ids = tuple(message.message_id for message in mailbox_messages)
            content = (
                "\n".join(
                    (
                        *(message.content for message in mailbox_messages),
                        task_content,
                    )
                )
                if mailbox_messages
                else task_content
            )
            user_item_data: JsonObject = {
                "agentFollowup": {
                    "sourceThreadId": caller_thread_id,
                    "targetThreadId": record.thread_id,
                    "taskContent": task_content,
                    "requestedProviderId": provider_id,
                    "requestedModelId": model_id,
                    "requestedReasoningEffort": reasoning_effort,
                    "sourceTaskName": source_task_name,
                }
            }
            prepared = self._ports.runs.prepare_turn(
                thread_id=record.thread_id,
                content=content,
                run_config_template=selection.template,
                client_request_id=client_request_id,
                user_item_data=user_item_data,
                agent_mailbox_message_ids=mailbox_message_ids,
            )
            if not prepared.newly_created:
                capacity.release()
                return self._followup_payload(
                    prepared,
                    record,
                    mailbox_message_ids=mailbox_message_ids,
                )
            for event in prepared.initial_events:
                await self._publish(event)
            self._terminal_events[prepared.run_id] = asyncio.Event()
            try:
                await self._enqueue(prepared.run_id, capacity)
            except Exception as error:
                self._release_run(prepared.run_id)
                raise AgentControlError(
                    "agent_unavailable",
                    f"Failed to enqueue follow-up Agent Run: {error}",
                ) from error
            return self._followup_payload(
                prepared,
                record,
                mailbox_message_ids=mailbox_message_ids,
            )
        except BaseException:
            capacity.release()
            raise

    async def list_agents(
        self,
        *,
        caller_thread_id: str,
        path_prefix: str | None,
    ) -> tuple[JsonObject, ...]:
        records = self._registry.list_live(
            caller_thread_id=caller_thread_id,
            path_prefix=path_prefix,
        )
        return tuple(record.to_wire() for record in records)

    async def wait(
        self,
        *,
        caller_thread_id: str,
        target: str,
        timeout_ms: int,
        cancellation: CancellationToken,
    ) -> JsonObject:
        if timeout_ms < 1 or timeout_ms > MAX_WAIT_AGENT_TIMEOUT_MS:
            raise AgentControlError(
                "invalid_timeout",
                f"timeoutMs must be between 1 and {MAX_WAIT_AGENT_TIMEOUT_MS}",
            )
        record = self._registry.resolve(
            caller_thread_id=caller_thread_id,
            target=target,
            include_closed=True,
        )
        if record.latest_run_id is None:
            return self._payload(record, timed_out=False)
        status = record.latest_run_status
        if status in {"completed", "failed", "cancelled", "idle"}:
            return self._payload(record, timed_out=False)
        terminal = await self._wait_for_run_terminal(
            record.latest_run_id,
            timeout_ms=timeout_ms,
            cancellation=cancellation,
        )
        current = self._registry.get(record.thread_id) or record
        return self._payload(current, timed_out=not terminal)

    async def interrupt(
        self,
        *,
        caller_thread_id: str,
        target: str,
    ) -> JsonObject:
        record = self._registry.resolve(
            caller_thread_id=caller_thread_id,
            target=target,
        )
        previous_status = record.latest_run_status
        interrupted = False
        if record.latest_run_id is not None and previous_status in {"queued", "running"}:
            interrupted = await self._cancel_run(record.latest_run_id)
        return {
            **record.to_wire(),
            "previousStatus": previous_status,
            "interrupted": interrupted,
        }

    async def close_agent(
        self,
        *,
        caller_thread_id: str,
        target: str,
    ) -> JsonObject:
        record = self._registry.resolve(
            caller_thread_id=caller_thread_id,
            target=target,
            include_closed=True,
        )
        previous_status = record.latest_run_status
        subtree = self._registry.subtree(record.thread_id)
        active_run_ids = tuple(
            candidate.latest_run_id
            for candidate in subtree
            if candidate.latest_run_id is not None
            and candidate.latest_run_status in {"queued", "running"}
        )
        for run_id in active_run_ids:
            await self._cancel_run(run_id)
        if active_run_ids:
            terminal = await asyncio.gather(
                *(
                    self._wait_for_run_terminal(run_id, timeout_ms=0, cancellation=None)
                    for run_id in active_run_ids
                )
            )
            if not all(terminal):
                raise AgentControlError(
                    "agent_close_timeout",
                    "Timed out waiting for the Agent subtree to settle before closing",
                )
        closed_ids: list[str] = []
        for candidate in subtree:
            if candidate.closed:
                continue
            outcome = self._threads.archive({"threadId": candidate.thread_id})
            for event in outcome.events_after_ack:
                await self._publish(event)
            closed_ids.append(candidate.thread_id)
        return {
            "threadId": record.thread_id,
            "target": record.to_wire(),
            "previousStatus": previous_status,
            "closedAgentIds": closed_ids,
            "alreadyClosed": not closed_ids and record.closed,
        }

    def close(self) -> None:
        for event in self._terminal_events.values():
            event.set()
        self._terminal_events.clear()

    async def _spawn_non_blocking(
        self,
        *,
        parent_run_id: str,
        request_id: str,
        message: str,
        child_title: str,
        child_depth: int,
        parent_config: RunConfig,
        selection: _ExecutionSelection,
        existing: AgentThreadSnapshot | None,
        capacity: AgentCapacityLease,
        cancellation: CancellationToken,
    ) -> JsonObject:
        if existing is None:
            active_count = self._ports.graph.active_agent_child_count(parent_run_id)
            if active_count >= self._max_active_per_run:
                raise AgentControlError(
                    "agent_concurrency_limit",
                    f"Run already has {active_count} live child Agents "
                    f"(max {self._max_active_per_run}); wait for one to settle first.",
                )
            identity = self._child_identity(
                parent_run_id=parent_run_id,
                parent_thread_id=parent_config.thread_id,
                task_name=child_title,
                depth=child_depth,
            )
            cancellation.raise_if_cancelled()
            thread, created_event, created = self._ports.graph.create_thread_once(
                child_title,
                f"subagent-thread:{request_id}",
                workspace=parent_config.workspace,
                origin="agent",
                agent=identity,
            )
            if created:
                await self._publish(created_event)
        else:
            if existing.closed:
                raise AgentControlError("agent_closed", "Agent is closed")
            thread = self._ports.threads.get_thread(existing.thread_id).thread
        prepared = self._ports.runs.prepare_turn(
            thread_id=thread.id,
            content=message,
            run_config_template=selection.template,
            client_request_id=f"subagent-turn:{request_id}",
        )
        if not prepared.newly_created:
            capacity.release()
            return self._payload(
                self._registry.get(thread.id) or self._require_record(thread.id),
                timed_out=False,
            )
        for event in prepared.initial_events:
            await self._publish(event)
        self._terminal_events[prepared.run_id] = asyncio.Event()
        try:
            await self._enqueue(prepared.run_id, capacity)
        except Exception as error:
            capacity.release()
            self._release_run(prepared.run_id)
            raise AgentControlError(
                "agent_unavailable",
                f"Failed to enqueue child Agent Run: {error}",
            ) from error
        return self._payload(
            self._registry.get(thread.id) or self._require_record(thread.id),
            timed_out=False,
        )

    def _child_identity(
        self,
        *,
        parent_run_id: str,
        parent_thread_id: str,
        task_name: str,
        depth: int,
    ) -> AgentIdentity:
        parent = self._ports.graph.agent_identity(parent_thread_id)
        parent_path = parent.path if parent is not None else "root"
        path = self._ports.graph.unique_agent_path(f"{parent_path}/{_agent_slug(task_name)}")
        return AgentIdentity(
            parent_run_id=parent_run_id,
            parent_thread_id=parent_thread_id,
            path=path,
            depth=depth,
            role="worker",
            nickname=task_name,
        )

    def _execution_selection(
        self,
        *,
        base_config: RunConfig,
        provider_id: str | None,
        model_id: str | None,
        reasoning_effort: str | None,
        require_tools: bool,
        refresh: bool = False,
    ) -> _ExecutionSelection:
        if (provider_id is None) != (model_id is None):
            raise AgentControlError(
                "agent_execution_config_invalid",
                "provider_id and model_id must be provided together",
            )
        for label, value in (
            ("provider_id", provider_id),
            ("model_id", model_id),
            ("reasoning_effort", reasoning_effort),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                raise AgentControlError(
                    "agent_execution_config_invalid",
                    f"{label} must be a non-empty string",
                )
        try:
            if provider_id is not None and model_id is not None:
                provider = self._resolve_execution(
                    provider_id.strip(),
                    model_id.strip(),
                    reasoning_effort.strip() if reasoning_effort is not None else None,
                )
            elif reasoning_effort is not None:
                provider = self._resolve_execution(
                    base_config.provider_id,
                    base_config.model_id,
                    reasoning_effort.strip(),
                )
            elif refresh:
                provider = self._resolve_execution(
                    base_config.provider_id,
                    base_config.model_id,
                    base_config.reasoning_effort,
                )
            else:
                provider = base_config.template.provider
        except ValueError as error:
            raise AgentControlError(
                "agent_execution_config_invalid",
                str(error),
            ) from error
        if require_tools and not provider.supports_tools:
            raise AgentControlError(
                "agent_execution_config_invalid",
                "selected Agent model does not support tools",
            )
        return _ExecutionSelection(
            template=replace(base_config.template, provider=provider)
        )

    def _assert_agent_tree_budget(self, run_id: str, *, phase: str) -> None:
        try:
            self._ports.budget.assert_agent_tree_budget(run_id, phase=phase)
        except AgentTreeBudgetExceededError as error:
            raise AgentControlError(error.reason_code, str(error)) from error

    def _communication(
        self,
        *,
        caller_thread_id: str,
        kind: AgentMessageKind,
        message: str,
    ) -> tuple[str, str]:
        identity = self._ports.graph.agent_identity(caller_thread_id)
        source_task_name = identity.path if identity is not None else "root"
        return (
            source_task_name,
            render_agent_message_content(
                kind=kind,
                source_thread_id=caller_thread_id,
                source_task_name=source_task_name,
                message=message,
            ),
        )

    def _communication_content(
        self,
        *,
        caller_thread_id: str,
        kind: AgentMessageKind,
        message: str,
    ) -> str:
        _source_task_name, content = self._communication(
            caller_thread_id=caller_thread_id,
            kind=kind,
            message=message,
        )
        return content

    def _message_payload(
        self,
        record: AgentThreadSnapshot,
        *,
        run_id: str,
        delivery: str,
        mailbox_message_id: str | None = None,
        mailbox_status: str | None = None,
        pending_mailbox_count: int | None = None,
    ) -> JsonObject:
        return {
            "accepted": True,
            "delivery": delivery,
            "threadId": record.thread_id,
            "runId": run_id,
            "taskName": record.path,
            "nickname": record.nickname,
            "status": record.latest_run_status,
            "providerId": record.provider_id,
            "modelId": record.model_id,
            "reasoningEffort": record.reasoning_effort,
            "mailboxMessageId": mailbox_message_id,
            "mailboxStatus": mailbox_status,
            "pendingMailboxCount": (
                pending_mailbox_count
                if pending_mailbox_count is not None
                else record.pending_mailbox_count
            ),
        }

    def _followup_payload(
        self,
        prepared: PreparedTurn,
        record: AgentThreadSnapshot,
        *,
        mailbox_message_ids: tuple[str, ...] = (),
    ) -> JsonObject:
        config = self._ports.runs.get_run_config(prepared.run_id)
        current = self._registry.get(prepared.thread_id) or record
        return {
            "accepted": True,
            "threadId": prepared.thread_id,
            "turnId": prepared.turn_id,
            "runId": prepared.run_id,
            "taskName": current.path,
            "nickname": current.nickname,
            "status": self._ports.runs.run_status(prepared.run_id),
            "providerId": config.provider_id,
            "modelId": config.model_id,
            "reasoningEffort": config.reasoning_effort,
            "mailboxMessageCount": len(mailbox_message_ids),
            "mailboxMessageIds": list(mailbox_message_ids),
            "pendingMailboxCount": current.pending_mailbox_count,
        }

    def _payload(self, record: AgentThreadSnapshot, *, timed_out: bool) -> JsonObject:
        payload = record.to_wire()
        run_id = record.latest_run_id
        payload["runId"] = run_id or ""
        payload["summary"] = (
            self._ports.runs.final_assistant_message_for_run(run_id) if run_id else ""
        )
        payload["timedOut"] = timed_out
        return payload

    def _release_run(self, run_id: str) -> None:
        wait_event = self._terminal_events.pop(run_id, None)
        if wait_event is not None:
            wait_event.set()

    async def _wait_for_run_terminal(
        self,
        run_id: str,
        *,
        timeout_ms: int,
        cancellation: CancellationToken | None,
    ) -> bool:
        try:
            status = self._ports.runs.run_status(run_id)
        except LookupError:
            raise AgentControlError("agent_not_found", "Agent Run was not found") from None
        if status in {"completed", "failed", "cancelled"}:
            return True
        event = self._terminal_events.setdefault(run_id, asyncio.Event())
        notification = asyncio.create_task(event.wait())
        cancel_wait = asyncio.create_task(cancellation.wait()) if cancellation else None
        try:
            waiters: set[asyncio.Task[Any]] = {notification}
            if cancel_wait is not None:
                waiters.add(cancel_wait)
            timeout = self._close_timeout_seconds if timeout_ms == 0 else timeout_ms / 1000
            await asyncio.wait(
                waiters,
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if cancellation is not None:
                cancellation.raise_if_cancelled()
            return self._ports.runs.run_status(run_id) in {"completed", "failed", "cancelled"}
        finally:
            notification.cancel()
            if cancel_wait is not None:
                cancel_wait.cancel()
                await asyncio.gather(cancel_wait, return_exceptions=True)
            await asyncio.gather(notification, return_exceptions=True)

    def _require_record(self, thread_id: str) -> AgentThreadSnapshot:
        record = self._registry.get(thread_id)
        if record is None:
            raise AgentControlError("agent_not_found", "Agent Thread was not found")
        return record


__all__ = [
    "AgentControlService",
    "DEFAULT_AGENT_MAX_DEPTH",
    "MIN_AGENT_MAX_DEPTH",
    "MAX_AGENT_MAX_DEPTH",
    "AGENT_MAX_ACTIVE_PER_RUN",
    "AGENT_MAX_DEPTH_ENV",
    "agent_depth_limit",
]
