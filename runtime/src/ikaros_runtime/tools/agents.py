"""Tools for spawning child Agents and waiting for an explicit bounded result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..agent_constants import (
    AGENT_TASK_NAME_MAX_CHARS,
    DEFAULT_WAIT_AGENT_TIMEOUT_MS,
    MAX_WAIT_AGENT_TIMEOUT_MS,
)
from ..cancellation import CancellationToken
from ..domain import JsonObject
from ..json_codec import dumps as json_dumps
from ..reasoning import REASONING_EFFORT_LEVELS
from .core import (
    ToolCall,
    ToolDefinition,
    ToolExecutionContext,
    ToolResult,
    require_exact_arguments,
)

SPAWN_AGENT_TOOL_NAME = "spawn_agent"
WAIT_AGENT_TOOL_NAME = "wait_agent"
SEND_MESSAGE_TOOL_NAME = "send_message"
FOLLOWUP_TASK_TOOL_NAME = "followup_task"
LIST_AGENTS_TOOL_NAME = "list_agents"
INTERRUPT_AGENT_TOOL_NAME = "interrupt_agent"
CLOSE_AGENT_TOOL_NAME = "close_agent"


class AgentBackend(Protocol):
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
    ) -> JsonObject: ...

    async def wait(
        self,
        *,
        caller_thread_id: str,
        target: str,
        timeout_ms: int,
        cancellation: CancellationToken,
    ) -> JsonObject: ...

    async def send_message(
        self,
        *,
        caller_thread_id: str,
        request_id: str,
        target: str,
        message: str,
    ) -> JsonObject: ...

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
    ) -> JsonObject: ...

    async def list_agents(
        self,
        *,
        caller_thread_id: str,
        path_prefix: str | None,
    ) -> tuple[JsonObject, ...]: ...

    async def interrupt(
        self,
        *,
        caller_thread_id: str,
        target: str,
    ) -> JsonObject: ...

    async def close_agent(
        self,
        *,
        caller_thread_id: str,
        target: str,
    ) -> JsonObject: ...


def _execution_overrides(
    arguments: dict[str, object],
) -> tuple[tuple[str | None, str | None, str | None], str | None]:
    provider_id = arguments.get("provider_id")
    model_id = arguments.get("model_id")
    reasoning_effort = arguments.get("reasoning_effort")
    if (provider_id is None) != (model_id is None):
        return (None, None, None), "provider_id and model_id must be provided together"
    for label, value in (
        ("provider_id", provider_id),
        ("model_id", model_id),
    ):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            return (None, None, None), f"{label} must be a non-empty string"
    if reasoning_effort is not None and (
        not isinstance(reasoning_effort, str)
        or reasoning_effort not in REASONING_EFFORT_LEVELS
    ):
        return (None, None, None), "reasoning_effort is invalid"
    return (
        provider_id.strip() if isinstance(provider_id, str) else None,
        model_id.strip() if isinstance(model_id, str) else None,
        reasoning_effort if isinstance(reasoning_effort, str) else None,
    ), None


@dataclass(frozen=True, slots=True)
class SpawnAgentTool:
    """Accept a self-contained child task and return before it settles."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=SPAWN_AGENT_TOOL_NAME,
            description=(
                "Spawn a child Agent and return immediately with taskName, nickname, "
                "threadId, runId, and status. The child keeps running after this Run "
                "settles. Its terminal result is delivered as a subagent notification "
                "in this parent Thread. Use wait_agent only when the result is needed now. "
                "Optional provider_id/model_id/reasoning_effort override the inherited "
                "execution profile."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "message": {"type": "string", "minLength": 1},
                    "task_name": {
                        "type": "string",
                        "minLength": 1,
                        "maxLength": AGENT_TASK_NAME_MAX_CHARS,
                    },
                    "provider_id": {"type": "string", "minLength": 1},
                    "model_id": {"type": "string", "minLength": 1},
                    "reasoning_effort": {"type": "string", "minLength": 1},
                },
                "required": ["message", "task_name"],
                "additionalProperties": False,
            },
            mutating=True,
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"message", "task_name"},
            optional={"provider_id", "model_id", "reasoning_effort"},
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        message = call.arguments["message"]
        task_name = call.arguments["task_name"]
        if not isinstance(message, str) or not message.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="message must be a non-empty string",
            )
        if (
            not isinstance(task_name, str)
            or not task_name.strip()
            or len(task_name) > AGENT_TASK_NAME_MAX_CHARS
        ):
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="task_name is invalid",
            )
        (provider_id, model_id, reasoning_effort), execution_error = _execution_overrides(
            call.arguments
        )
        if execution_error is not None:
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message=execution_error,
            )
        try:
            payload = await self.backend.spawn(
                parent_run_id=context.run_id,
                request_id=context.item_id,
                message=message,
                task_name=task_name.strip(),
                cancellation=cancellation,
                provider_id=provider_id,
                model_id=model_id,
                reasoning_effort=reasoning_effort,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_spawn_failed")),
                message=str(error),
            )
        except LookupError as error:
            return ToolResult.rejected(
                call, code="agent_not_found", message=str(error)
            )
        cancellation.raise_if_cancelled()
        status = str(payload.get("status", "failed"))
        thread_id = str(payload.get("threadId", ""))
        run_id = str(payload.get("runId", ""))
        accepted_task_name = str(payload.get("taskName", ""))
        nickname = payload.get("nickname")
        output = (
            f"Spawned Agent {accepted_task_name or task_name!r} "
            f"(thread {thread_id} / run {run_id}, status: {status}). "
            "Completion will be delivered to this parent Thread; use wait_agent for an "
            "explicit bounded wait."
        )
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=output,
            details={
                "threadId": thread_id,
                "runId": run_id,
                "taskName": accepted_task_name,
                "nickname": nickname,
                "status": status,
                "providerId": payload.get("providerId"),
                "modelId": payload.get("modelId"),
                "reasoningEffort": payload.get("reasoningEffort"),
            },
        )


@dataclass(frozen=True, slots=True)
class WaitAgentTool:
    """Wait a bounded amount of time for one child Agent to reach a terminal state."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=WAIT_AGENT_TOOL_NAME,
            description=(
                "Wait up to timeoutMs for a spawned child Agent selected by target to "
                "settle. Returns its "
                "status and final message when available. Timeout does not cancel the "
                "child. Default 30000ms; maximum 300000ms."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "minLength": 1},
                    "timeoutMs": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_WAIT_AGENT_TIMEOUT_MS,
                    },
                },
                "required": ["target"],
                "additionalProperties": False,
            },
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"target"},
            optional={"timeoutMs"},
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        target = call.arguments["target"]
        timeout_ms = call.arguments.get("timeoutMs", DEFAULT_WAIT_AGENT_TIMEOUT_MS)
        if not isinstance(target, str) or not target.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="target must be a non-empty string",
            )
        if (
            not isinstance(timeout_ms, int)
            or isinstance(timeout_ms, bool)
            or timeout_ms < 1
            or timeout_ms > MAX_WAIT_AGENT_TIMEOUT_MS
        ):
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message=f"timeoutMs must be between 1 and {MAX_WAIT_AGENT_TIMEOUT_MS}",
            )
        try:
            payload = await self.backend.wait(
                caller_thread_id=context.thread_id,
                target=target.strip(),
                timeout_ms=timeout_ms,
                cancellation=cancellation,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_wait_failed")),
                message=str(error),
            )
        except LookupError as error:
            return ToolResult.rejected(call, code="agent_not_found", message=str(error))
        cancellation.raise_if_cancelled()
        status = str(payload.get("status", "failed"))
        summary = str(payload.get("summary", ""))
        timed_out = payload.get("timedOut") is True
        if timed_out:
            output = f"Agent is still {status} after waiting {timeout_ms}ms."
        elif status == "completed":
            output = summary or "Agent completed without a final message."
        elif status == "failed":
            output = "Agent failed."
        elif status == "cancelled":
            output = "Agent was cancelled."
        else:
            output = f"Agent status is {status}."
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=not timed_out and status == "completed",
            output=output,
            details={
                "threadId": str(payload.get("threadId", "")),
                "runId": str(payload.get("runId", "")),
                "taskName": str(payload.get("taskName", "")),
                "nickname": payload.get("nickname"),
                "status": status,
                "timedOut": timed_out,
                "providerId": payload.get("providerId"),
                "modelId": payload.get("modelId"),
                "reasoningEffort": payload.get("reasoningEffort"),
            },
        )


@dataclass(frozen=True, slots=True)
class SendMessageTool:
    """Send persisted guidance to a queued or running Agent."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=SEND_MESSAGE_TOOL_NAME,
            description=(
                "Send guidance to an Agent. If a Run is queued or running, persist "
                "the message as steer input for its next model step. If the Agent is "
                "idle or closed, persist it in a durable mailbox without starting a "
                "Turn; the next followup_task consumes queued messages first."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "minLength": 1},
                    "message": {"type": "string", "minLength": 1},
                },
                "required": ["target", "message"],
                "additionalProperties": False,
            },
            mutating=True,
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"target", "message"},
            optional=set(),
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        target = call.arguments["target"]
        message = call.arguments["message"]
        if not isinstance(target, str) or not target.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="target must be a non-empty string",
            )
        if not isinstance(message, str) or not message.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="message must be a non-empty string",
            )
        try:
            payload = await self.backend.send_message(
                caller_thread_id=context.thread_id,
                request_id=context.item_id,
                target=target.strip(),
                message=message,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_message_failed")),
                message=str(error),
            )
        cancellation.raise_if_cancelled()
        task_name = str(payload.get("taskName", ""))
        run_id = str(payload.get("runId", ""))
        status = str(payload.get("status", "unknown"))
        delivery = str(payload.get("delivery", "steered"))
        pending_mailbox_count = payload.get("pendingMailboxCount")
        output = (
            f"Queued guidance for Agent {task_name or target}; "
            "it will be delivered before the next follow-up task."
            if delivery == "queued"
            else f"Delivered guidance to Agent {task_name or target} "
            f"(run {run_id}, status: {status})."
        )
        details = {
            "accepted": payload.get("accepted") is True,
            "delivery": delivery,
            "threadId": str(payload.get("threadId", "")),
            "runId": run_id,
            "taskName": task_name,
            "nickname": payload.get("nickname"),
            "status": status,
            "providerId": payload.get("providerId"),
            "modelId": payload.get("modelId"),
            "reasoningEffort": payload.get("reasoningEffort"),
        }
        if delivery == "queued":
            details.update(
                {
                    "mailboxMessageId": payload.get("mailboxMessageId"),
                    "mailboxStatus": payload.get("mailboxStatus"),
                    "pendingMailboxCount": (
                        pending_mailbox_count
                        if isinstance(pending_mailbox_count, int)
                        else None
                    ),
                }
            )
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=output,
            details=details,
        )


@dataclass(frozen=True, slots=True)
class FollowupTaskTool:
    """Start work for an idle Agent or resume a closed Agent Thread."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=FOLLOWUP_TASK_TOOL_NAME,
            description=(
                "Start a new Turn for an idle Agent, or resume a closed Agent Thread. "
                "Pending mailbox messages are delivered before this task. The target "
                "must not have an active Run; use send_message for guidance to a "
                "running Agent. Optional provider_id/model_id/reasoning_effort "
                "replace the target Agent profile."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "target": {"type": "string", "minLength": 1},
                    "message": {"type": "string", "minLength": 1},
                    "provider_id": {"type": "string", "minLength": 1},
                    "model_id": {"type": "string", "minLength": 1},
                    "reasoning_effort": {"type": "string", "minLength": 1},
                },
                "required": ["target", "message"],
                "additionalProperties": False,
            },
            mutating=True,
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"target", "message"},
            optional={"provider_id", "model_id", "reasoning_effort"},
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        target = call.arguments["target"]
        message = call.arguments["message"]
        if not isinstance(target, str) or not target.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="target must be a non-empty string",
            )
        if not isinstance(message, str) or not message.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="message must be a non-empty string",
            )
        (provider_id, model_id, reasoning_effort), execution_error = _execution_overrides(
            call.arguments
        )
        if execution_error is not None:
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message=execution_error,
            )
        try:
            payload = await self.backend.followup_task(
                caller_thread_id=context.thread_id,
                parent_run_id=context.run_id,
                request_id=context.item_id,
                target=target.strip(),
                message=message,
                cancellation=cancellation,
                provider_id=provider_id,
                model_id=model_id,
                reasoning_effort=reasoning_effort,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_followup_failed")),
                message=str(error),
            )
        cancellation.raise_if_cancelled()
        task_name = str(payload.get("taskName", ""))
        thread_id = str(payload.get("threadId", ""))
        turn_id = str(payload.get("turnId", ""))
        run_id = str(payload.get("runId", ""))
        status = str(payload.get("status", "unknown"))
        mailbox_message_ids = payload.get("mailboxMessageIds")
        mailbox_ids = (
            tuple(value for value in mailbox_message_ids if isinstance(value, str))
            if isinstance(mailbox_message_ids, list)
            else ()
        )
        mailbox_count = len(mailbox_ids)
        pending_mailbox_count = payload.get("pendingMailboxCount")
        details = {
            "accepted": payload.get("accepted") is True,
            "threadId": thread_id,
            "turnId": turn_id,
            "runId": run_id,
            "taskName": task_name,
            "nickname": payload.get("nickname"),
            "status": status,
            "providerId": payload.get("providerId"),
            "modelId": payload.get("modelId"),
            "reasoningEffort": payload.get("reasoningEffort"),
        }
        if "mailboxMessageIds" in payload:
            details.update(
                {
                    "mailboxMessageCount": mailbox_count,
                    "mailboxMessageIds": list(mailbox_ids),
                    "pendingMailboxCount": (
                        pending_mailbox_count
                        if isinstance(pending_mailbox_count, int)
                        else None
                    ),
                }
            )
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=(
                f"Started follow-up for Agent {task_name or target}"
                f"{f' with {mailbox_count} queued message(s)' if mailbox_count else ''} "
                f"(thread {thread_id} / run {run_id}, status: {status})."
            ),
            details=details,
        )


@dataclass(frozen=True, slots=True)
class ListAgentsTool:
    """List live Agents in the caller's persisted root tree."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=LIST_AGENTS_TOOL_NAME,
            description=(
                "List live child Agents in the current root Agent tree. Optional "
                "pathPrefix filters by canonical or caller-relative task path."
            ),
            input_schema={
                "type": "object",
                "properties": {"pathPrefix": {"type": "string", "minLength": 1}},
                "additionalProperties": False,
            },
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required=set(),
            optional={"pathPrefix"},
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        path_prefix = call.arguments.get("pathPrefix")
        if path_prefix is not None and (
            not isinstance(path_prefix, str) or not path_prefix.strip()
        ):
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="pathPrefix must be a non-empty string",
            )
        try:
            agents = await self.backend.list_agents(
                caller_thread_id=context.thread_id,
                path_prefix=path_prefix.strip() if isinstance(path_prefix, str) else None,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_list_failed")),
                message=str(error),
            )
        cancellation.raise_if_cancelled()
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=json_dumps(
                {"agents": list(agents)},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            details={"count": len(agents)},
        )


@dataclass(frozen=True, slots=True)
class InterruptAgentTool:
    """Interrupt one Agent's active Run without closing its Thread."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=INTERRUPT_AGENT_TOOL_NAME,
            description=(
                "Interrupt an Agent's current Run and return its previous status. "
                "The Agent Thread remains open for later follow-up work."
            ),
            input_schema={
                "type": "object",
                "properties": {"target": {"type": "string", "minLength": 1}},
                "required": ["target"],
                "additionalProperties": False,
            },
            mutating=True,
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"target"},
            optional=set(),
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        target = call.arguments["target"]
        if not isinstance(target, str) or not target.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="target must be a non-empty string",
            )
        try:
            payload = await self.backend.interrupt(
                caller_thread_id=context.thread_id,
                target=target.strip(),
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_interrupt_failed")),
                message=str(error),
            )
        cancellation.raise_if_cancelled()
        previous_status = str(payload.get("previousStatus", "idle"))
        task_name = str(payload.get("taskName", ""))
        interrupted = payload.get("interrupted") is True
        output = (
            f"Interrupted Agent {task_name} (previous status: {previous_status})."
            if interrupted
            else f"Agent {task_name or target} was already {previous_status}."
        )
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=output,
            details={
                "threadId": str(payload.get("threadId", "")),
                "taskName": task_name,
                "previousStatus": previous_status,
                "interrupted": interrupted,
            },
        )


@dataclass(frozen=True, slots=True)
class CloseAgentTool:
    """Close one Agent subtree while retaining its history."""

    backend: AgentBackend

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name=CLOSE_AGENT_TOOL_NAME,
            description=(
                "Close an Agent and all of its descendants when they are no longer "
                "needed. Active Runs are interrupted first; Threads and history remain."
            ),
            input_schema={
                "type": "object",
                "properties": {"target": {"type": "string", "minLength": 1}},
                "required": ["target"],
                "additionalProperties": False,
            },
            mutating=True,
        )

    async def execute(
        self,
        call: ToolCall,
        *,
        cancellation: CancellationToken,
        context: ToolExecutionContext,
    ) -> ToolResult:
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"target"},
            optional=set(),
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        target = call.arguments["target"]
        if not isinstance(target, str) or not target.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="target must be a non-empty string",
            )
        try:
            payload = await self.backend.close_agent(
                caller_thread_id=context.thread_id,
                target=target.strip(),
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "agent_close_failed")),
                message=str(error),
            )
        cancellation.raise_if_cancelled()
        closed_ids = payload.get("closedAgentIds")
        closed_count = len(closed_ids) if isinstance(closed_ids, list) else 0
        output = (
            f"Closed {closed_count} Agent Thread(s)."
            if closed_count
            else "Agent subtree was already closed."
        )
        return ToolResult(
            tool_call_id=call.id,
            tool_name=call.name,
            ok=True,
            output=output,
            details={
                "threadId": str(payload.get("threadId", "")),
                "closedCount": closed_count,
                "alreadyClosed": payload.get("alreadyClosed") is True,
            },
        )


__all__ = [
    "AGENT_TASK_NAME_MAX_CHARS",
    "CLOSE_AGENT_TOOL_NAME",
    "FOLLOWUP_TASK_TOOL_NAME",
    "CloseAgentTool",
    "FollowupTaskTool",
    "INTERRUPT_AGENT_TOOL_NAME",
    "InterruptAgentTool",
    "LIST_AGENTS_TOOL_NAME",
    "ListAgentsTool",
    "SEND_MESSAGE_TOOL_NAME",
    "SPAWN_AGENT_TOOL_NAME",
    "WAIT_AGENT_TOOL_NAME",
    "AgentBackend",
    "SendMessageTool",
    "SpawnAgentTool",
    "WaitAgentTool",
]
