"""Frozen Agent-tree resource limits and aggregate observations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

AGENT_TREE_MAX_TOKENS_ENV: Final = "IKAROS_AGENT_TREE_MAX_TOKENS"
AGENT_TREE_MAX_MODEL_CALLS_ENV: Final = "IKAROS_AGENT_TREE_MAX_MODEL_CALLS"
AGENT_TREE_MAX_WALL_SECONDS_ENV: Final = "IKAROS_AGENT_TREE_MAX_WALL_SECONDS"
AGENT_TREE_MAX_ACTIVE_AGENTS_ENV: Final = "IKAROS_AGENT_TREE_MAX_ACTIVE_AGENTS"

_BUDGET_KEYS = {
    "maxTotalTokens",
    "maxModelCalls",
    "maxWallSeconds",
    "maxActiveAgents",
}


def _positive_limit(value: object, *, label: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer or null")
    return value


def _environment_limit(name: str, environment: Mapping[str, str]) -> int | None:
    raw = environment.get(name)
    if raw is None or not raw.strip() or raw.strip() == "0":
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a positive integer, 0, or unset") from None
    if value < 1:
        raise ValueError(f"{name} must be a positive integer, 0, or unset")
    return value


@dataclass(frozen=True, slots=True)
class AgentTreeBudget:
    max_total_tokens: int | None = None
    max_model_calls: int | None = None
    max_wall_seconds: int | None = None
    max_active_agents: int | None = None

    def __post_init__(self) -> None:
        _positive_limit(self.max_total_tokens, label="maxTotalTokens")
        _positive_limit(self.max_model_calls, label="maxModelCalls")
        _positive_limit(self.max_wall_seconds, label="maxWallSeconds")
        _positive_limit(self.max_active_agents, label="maxActiveAgents")

    @classmethod
    def from_environment(
        cls,
        environment: Mapping[str, str] | None = None,
    ) -> AgentTreeBudget:
        import os

        source = os.environ if environment is None else environment
        return cls(
            max_total_tokens=_environment_limit(AGENT_TREE_MAX_TOKENS_ENV, source),
            max_model_calls=_environment_limit(AGENT_TREE_MAX_MODEL_CALLS_ENV, source),
            max_wall_seconds=_environment_limit(AGENT_TREE_MAX_WALL_SECONDS_ENV, source),
            max_active_agents=_environment_limit(AGENT_TREE_MAX_ACTIVE_AGENTS_ENV, source),
        )

    @classmethod
    def from_wire(cls, value: object) -> AgentTreeBudget:
        if not isinstance(value, dict) or set(value) != _BUDGET_KEYS:
            raise ValueError("Agent tree budget fields are invalid")
        return cls(
            max_total_tokens=_positive_limit(
                value["maxTotalTokens"], label="maxTotalTokens"
            ),
            max_model_calls=_positive_limit(
                value["maxModelCalls"], label="maxModelCalls"
            ),
            max_wall_seconds=_positive_limit(
                value["maxWallSeconds"], label="maxWallSeconds"
            ),
            max_active_agents=_positive_limit(
                value["maxActiveAgents"], label="maxActiveAgents"
            ),
        )

    def to_wire(self) -> dict[str, int | None]:
        return {
            "maxTotalTokens": self.max_total_tokens,
            "maxModelCalls": self.max_model_calls,
            "maxWallSeconds": self.max_wall_seconds,
            "maxActiveAgents": self.max_active_agents,
        }


@dataclass(frozen=True, slots=True)
class AgentTreeResources:
    input_tokens: int
    output_tokens: int
    cached_input_tokens: int
    reasoning_output_tokens: int
    total_tokens: int
    model_calls: int
    elapsed_seconds: int
    run_count: int
    agent_count: int
    active_agent_count: int
    active_run_count: int
    pending_mailbox_count: int

    def __post_init__(self) -> None:
        for label, value in (
            ("input tokens", self.input_tokens),
            ("output tokens", self.output_tokens),
            ("cached input tokens", self.cached_input_tokens),
            ("reasoning output tokens", self.reasoning_output_tokens),
            ("total tokens", self.total_tokens),
            ("model calls", self.model_calls),
            ("elapsed seconds", self.elapsed_seconds),
            ("Run count", self.run_count),
            ("Agent count", self.agent_count),
            ("active Agent count", self.active_agent_count),
            ("active Run count", self.active_run_count),
            ("pending mailbox count", self.pending_mailbox_count),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"Agent tree {label} is invalid")

    def to_wire(self) -> dict[str, int]:
        return {
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "cachedInputTokens": self.cached_input_tokens,
            "reasoningOutputTokens": self.reasoning_output_tokens,
            "totalTokens": self.total_tokens,
            "modelCalls": self.model_calls,
            "elapsedSeconds": self.elapsed_seconds,
            "runCount": self.run_count,
            "agentCount": self.agent_count,
            "activeAgentCount": self.active_agent_count,
            "activeRunCount": self.active_run_count,
            "pendingMailboxCount": self.pending_mailbox_count,
        }


@dataclass(frozen=True, slots=True)
class AgentTreeBudgetSnapshot:
    root_thread_id: str
    budget: AgentTreeBudget
    resources: AgentTreeResources
    exceeded_reasons: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.root_thread_id, str) or not self.root_thread_id:
            raise ValueError("Agent tree budget root Thread ID is invalid")
        if any(
            reason not in {"total_tokens", "model_calls", "wall_seconds", "active_agents"}
            for reason in self.exceeded_reasons
        ):
            raise ValueError("Agent tree exceeded reason is invalid")

    def to_wire(self) -> dict[str, Any]:
        return {
            "rootThreadId": self.root_thread_id,
            "budget": self.budget.to_wire(),
            "resources": self.resources.to_wire(),
            "exceededReasons": list(self.exceeded_reasons),
        }


def exceeded_reasons(
    budget: AgentTreeBudget,
    resources: AgentTreeResources,
) -> tuple[str, ...]:
    reasons: list[str] = []
    if budget.max_total_tokens is not None and resources.total_tokens >= budget.max_total_tokens:
        reasons.append("total_tokens")
    if budget.max_model_calls is not None and resources.model_calls >= budget.max_model_calls:
        reasons.append("model_calls")
    if budget.max_wall_seconds is not None and resources.elapsed_seconds >= budget.max_wall_seconds:
        reasons.append("wall_seconds")
    if (
        budget.max_active_agents is not None
        and resources.active_agent_count >= budget.max_active_agents
    ):
        reasons.append("active_agents")
    return tuple(reasons)


__all__ = [
    "AGENT_TREE_MAX_ACTIVE_AGENTS_ENV",
    "AGENT_TREE_MAX_MODEL_CALLS_ENV",
    "AGENT_TREE_MAX_TOKENS_ENV",
    "AGENT_TREE_MAX_WALL_SECONDS_ENV",
    "AgentTreeBudget",
    "AgentTreeBudgetSnapshot",
    "AgentTreeResources",
    "exceeded_reasons",
]
