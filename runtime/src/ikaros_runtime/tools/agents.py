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
from .core import (
    ToolCall,
    ToolDefinition,
    ToolExecutionContext,
    ToolResult,
    require_exact_arguments,
)

SPAWN_AGENT_TOOL_NAME = "spawn_agent"
WAIT_AGENT_TOOL_NAME = "wait_agent"
class AgentBackend(Protocol):
    async def spawn(
        self,
        *,
        parent_run_id: str,
        request_id: str,
        message: str,
        task_name: str,
        cancellation: CancellationToken,
    ) -> JsonObject: ...

    async def wait(
        self,
        *,
        thread_id: str,
        timeout_ms: int,
        cancellation: CancellationToken,
    ) -> JsonObject: ...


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
                "in this parent Thread. Use wait_agent only when the result is needed now."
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
            optional=set(),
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
        try:
            payload = await self.backend.spawn(
                parent_run_id=context.run_id,
                request_id=context.item_id,
                message=message,
                task_name=task_name.strip(),
                cancellation=cancellation,
            )
        except ValueError as error:
            return ToolResult.rejected(
                call,
                code=str(getattr(error, "code", "subagent_failed")),
                message=str(error),
            )
        except LookupError as error:
            return ToolResult.rejected(
                call, code="subagent_not_found", message=str(error)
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
                "Wait up to timeoutMs for a spawned child Agent to settle. Returns its "
                "status and final message when available. Timeout does not cancel the "
                "child. Default 30000ms; maximum 300000ms."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "threadId": {"type": "string", "minLength": 1},
                    "timeoutMs": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": MAX_WAIT_AGENT_TIMEOUT_MS,
                    },
                },
                "required": ["threadId"],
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
        del context
        cancellation.raise_if_cancelled()
        problem = require_exact_arguments(
            call.arguments,
            required={"threadId"},
            optional={"timeoutMs"},
        )
        if problem is not None:
            return ToolResult.rejected(call, code="invalid_arguments", message=problem)
        thread_id = call.arguments["threadId"]
        timeout_ms = call.arguments.get("timeoutMs", DEFAULT_WAIT_AGENT_TIMEOUT_MS)
        if not isinstance(thread_id, str) or not thread_id.strip():
            return ToolResult.rejected(
                call,
                code="invalid_arguments",
                message="threadId must be a non-empty string",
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
                thread_id=thread_id.strip(),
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
                "threadId": str(payload.get("threadId", thread_id)),
                "runId": str(payload.get("runId", "")),
                "taskName": str(payload.get("taskName", "")),
                "nickname": payload.get("nickname"),
                "status": status,
                "timedOut": timed_out,
            },
        )


__all__ = [
    "AGENT_TASK_NAME_MAX_CHARS",
    "SPAWN_AGENT_TOOL_NAME",
    "WAIT_AGENT_TOOL_NAME",
    "AgentBackend",
    "SpawnAgentTool",
    "WaitAgentTool",
]
