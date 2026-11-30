from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from ..channels.telegram.service import ChannelService
from ..domain import CommandOutcome
from ..errors import InvalidParamsError, MemoryOperationError, ProviderFailure
from ..services.files import FileService
from ..services.memories import MemoryService
from ..services.processes import ProcessService
from ..services.providers import ProviderService
from ..services.skills import SkillService
from ..services.threads import ThreadService
from ..services.turns import TurnService
from ..services.usage import UsageService
from .jsonrpc import jsonrpc_error
from .spec import (
    JSONRPC_VERSION,
    MEMORY_OPERATION_ERROR_CODE,
    MEMORY_OPERATION_ERROR_MESSAGE,
    RPC_METHOD_SET,
)

_LOGGER = logging.getLogger("ikaros_runtime")


@dataclass(frozen=True, slots=True)
class RouteResult:
    """A routed response plus work that must happen only after its ACK is sent."""

    response: dict[str, object]
    outcome: CommandOutcome | None = None
    shutdown_accepted: bool = False


class RuntimeRouter:
    """Dispatch initialized, object-parameter Runtime RPCs to application services.

    Connection-level validation, initialization, protected-value checks, response
    delivery, and post-ACK outcome completion remain owned by the server layer.
    """

    def __init__(
        self,
        threads: ThreadService,
        turns: TurnService,
        providers: ProviderService,
        usage: UsageService,
        skills: SkillService,
        memories: MemoryService,
        files: FileService,
        processes: ProcessService | None = None,
        channels: ChannelService | None = None,
    ) -> None:
        self._threads = threads
        self._turns = turns
        self._providers = providers
        self._usage = usage
        self._skills = skills
        self._memories = memories
        self._files = files
        self._processes = processes
        self._channels = channels

    def _require_channels(self) -> ChannelService:
        if self._channels is None:
            raise InvalidParamsError("channel support is unavailable")
        return self._channels

    async def dispatch(
        self,
        request_id: object,
        method: str,
        params: dict[str, Any],
    ) -> RouteResult:
        outcome: CommandOutcome | None = None
        if method not in RPC_METHOD_SET:
            return RouteResult(jsonrpc_error(request_id, -32601, "method not found"))
        result: dict[str, object]
        try:
            if method == "runtime.shutdown":
                result = {"accepted": True}
            elif method == "thread.create":
                outcome = self._threads.create(params)
                result = outcome.result
            elif method == "thread.rename":
                outcome = self._threads.rename(params)
                result = outcome.result
            elif method == "thread.archive":
                outcome = self._threads.archive(params)
                result = outcome.result
            elif method == "thread.unarchive":
                outcome = self._threads.unarchive(params)
                result = outcome.result
            elif method == "thread.get":
                result = self._threads.get(params)
            elif method == "thread.list":
                result = self._threads.list(params)
            elif method == "agent.tree":
                result = self._threads.agent_tree(params)
            elif method == "provider.list":
                result = self._providers.list_providers(params)
            elif method == "provider.configure":
                result = self._providers.configure_provider(params)
            elif method == "provider.discover_models":
                result = await self._providers.discover_provider_models(params)
            elif method == "provider.disconnect":
                result = self._providers.disconnect_provider(params)
            elif method == "provider.remove":
                result = self._providers.remove_provider(params)
            elif method == "model.list":
                result = self._providers.list_models(params)
            elif method == "model.set_enabled":
                result = self._providers.set_model_enabled(params)
            elif method == "model.set_limits":
                result = self._providers.set_model_limits(params)
            elif method == "skill.list":
                result = self._skills.list_skills(params)
            elif method == "skill.set_enabled":
                result = self._skills.set_enabled(params)
            elif method == "memory.create":
                result = self._memories.create(params)
            elif method == "memory.correct":
                result = self._memories.correct(params)
            elif method == "memory.forget":
                result = self._memories.forget(params)
            elif method == "memory.list":
                result = self._memories.list(params)
            elif method == "memory.get":
                result = self._memories.get(params)
            elif method == "file.preview":
                result = await self._files.preview(params)
            elif method == "file.change.get":
                result = self._files.get_change(params)
            elif method == "turn.start":
                outcome = self._turns.start_turn(params)
                result = outcome.result
            elif method == "turn.list":
                result = self._turns.list(params)
            elif method == "run.cancel":
                outcome = self._turns.cancel_run(params)
                result = outcome.result
            elif method == "process.read":
                if self._processes is None:
                    raise InvalidParamsError("process control is unavailable")
                result = self._processes.read(params)
            elif method == "process.stop":
                if self._processes is None:
                    raise InvalidParamsError("process control is unavailable")
                result = await self._processes.stop(params)
            elif method == "run.steer":
                outcome = await self._turns.steer_run(params)
                result = outcome.result
            elif method == "event.replay":
                result = self._turns.replay_events(params)
            elif method == "usage.read":
                result = self._usage.read(params)
            elif method == "channel.list":
                result = self._require_channels().list_channels(params)
            elif method == "channel.configure":
                result = await self._require_channels().configure(params)
            elif method == "channel.test":
                result = await self._require_channels().test(params)
            elif method == "channel.resetBinding":
                result = await self._require_channels().reset_binding(params)
            else:  # pragma: no cover - guarded by the exhaustive protocol registry above
                raise AssertionError(f"registered Runtime method is not dispatched: {method}")
        except InvalidParamsError as error:
            return RouteResult(jsonrpc_error(request_id, -32602, str(error)))
        except MemoryOperationError as error:
            return RouteResult(
                jsonrpc_error(
                    request_id,
                    MEMORY_OPERATION_ERROR_CODE,
                    MEMORY_OPERATION_ERROR_MESSAGE,
                    data={"reasonCode": error.reason_code},
                )
            )
        except ProviderFailure as error:
            return RouteResult(jsonrpc_error(request_id, -32010, str(error)))
        except Exception:
            _LOGGER.error("Unhandled Runtime method failure")
            return RouteResult(jsonrpc_error(request_id, -32603, "internal error"))

        response: dict[str, object] = {
            "jsonrpc": JSONRPC_VERSION,
            "id": request_id,
            "result": result,
        }
        return RouteResult(
            response=response,
            outcome=outcome,
            shutdown_accepted=method == "runtime.shutdown",
        )


__all__ = ["RouteResult", "RuntimeRouter"]
