from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from ..domain import (
    WORKSPACE_KINDS,
    CommandOutcome,
    JournalEvent,
    JsonObject,
    WorkspaceKind,
    WorkspaceSummary,
)
from ..errors import InvalidParamsError
from ..storage import SqliteRuntimeStore
from ..storage.thread_catalog import THREAD_CATALOG_DEFAULT_LIMIT, THREAD_CATALOG_MAX_LIMIT

RequestSafetyCheck = Callable[[object], None]
ManagedWorkspaceFactory = Callable[[str, str], WorkspaceSummary]
_MAX_WORKSPACE_ID_LENGTH = 200
_MAX_WORKSPACE_NAME_LENGTH = 200
_MAX_WORKSPACE_ROOT_LENGTH = 4096


class ThreadService:
    def __init__(
        self,
        store: SqliteRuntimeStore,
        assert_request_safe: RequestSafetyCheck,
        *,
        managed_workspace_factory: ManagedWorkspaceFactory | None = None,
    ) -> None:
        self._store = store
        self._assert_request_safe = assert_request_safe
        self._managed_workspace_factory = managed_workspace_factory

    def create(
        self, params: dict[str, Any], *, origin: str = "user"
    ) -> CommandOutcome:
        unknown = set(params) - {"title", "workspace", "clientRequestId"}
        if unknown:
            raise InvalidParamsError("thread.create contains unsupported parameters")
        title = title_from(params.get("title"))
        client_request_id = client_request_id_from(params)
        workspace = workspace_from_wire(params.get("workspace"))
        managed_workspace = (
            self._managed_workspace_factory if workspace is None else None
        )
        self._assert_request_safe(
            (title, workspace.to_wire() if workspace else None, client_request_id)
        )
        if client_request_id is None:
            thread, event = self._store.create_thread(
                title,
                workspace=workspace,
                managed_workspace=managed_workspace,
                origin=origin,
            )
            created = True
        else:
            try:
                thread, event, created = self._store.create_thread_once(
                    title,
                    client_request_id,
                    workspace=workspace,
                    managed_workspace=managed_workspace,
                    origin=origin,
                )
            except LookupError as error:
                raise InvalidParamsError(str(error)) from error
        return CommandOutcome(
            result={"thread": thread.to_wire(), "event": event.to_wire()},
            events_after_ack=(event,) if created else (),
        )

    def list(self, params: dict[str, Any]) -> dict[str, Any]:
        unknown = set(params) - {"cursor", "limit", "archived"}
        if unknown:
            raise InvalidParamsError("thread.list contains unsupported parameters")
        cursor: str | None = None
        if "cursor" in params:
            raw_cursor = params["cursor"]
            if not isinstance(raw_cursor, str) or not raw_cursor:
                raise InvalidParamsError("thread.list cursor must be a non-empty string")
            cursor = raw_cursor
        limit = params.get("limit", THREAD_CATALOG_DEFAULT_LIMIT)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise InvalidParamsError("thread.list limit must be an integer")
        if limit < 1 or limit > THREAD_CATALOG_MAX_LIMIT:
            raise InvalidParamsError(
                f"thread.list limit must be between 1 and {THREAD_CATALOG_MAX_LIMIT}"
            )
        archived = params.get("archived", False)
        if not isinstance(archived, bool):
            raise InvalidParamsError("thread.list archived must be a boolean")
        try:
            return self._store.list_thread_page(
                cursor=cursor,
                limit=limit,
                archived=archived,
            ).to_wire()
        except ValueError as error:
            raise InvalidParamsError(str(error)) from error

    def get(self, params: dict[str, Any]) -> dict[str, Any]:
        if set(params) != {"threadId"}:
            raise InvalidParamsError("thread.get requires exactly one threadId")
        thread_id = record_id_from(params["threadId"], name="threadId")
        self._assert_request_safe(thread_id)
        try:
            return self._store.get_thread(thread_id).to_wire()
        except LookupError as error:
            raise InvalidParamsError(str(error)) from error

    def agent_tree(self, params: dict[str, Any]) -> dict[str, Any]:
        if set(params) != {"threadId"}:
            raise InvalidParamsError("agent.tree requires exactly one threadId")
        thread_id = record_id_from(params["threadId"], name="threadId")
        self._assert_request_safe(thread_id)
        try:
            root_thread_id = self._store.agent_root_thread_id(thread_id)
            root_thread = self._store.get_thread(root_thread_id).thread
            agents = self._store.agent_threads_in_root(
                root_thread_id=root_thread_id,
                include_closed=True,
            )
            tree_budget = self._store.agent_tree_budget_snapshot(root_thread_id)
        except LookupError as error:
            raise InvalidParamsError(str(error)) from error
        return {
            "rootThreadId": root_thread_id,
            "rootThread": root_thread.to_wire(),
            "agents": [agent.to_wire() for agent in agents],
            "budget": tree_budget.budget.to_wire(),
            "resources": tree_budget.resources.to_wire(),
            "exceededReasons": list(tree_budget.exceeded_reasons),
        }

    def rename(self, params: dict[str, Any]) -> CommandOutcome:
        if set(params) != {"threadId", "title"}:
            raise InvalidParamsError("thread.rename requires exactly threadId and title")
        thread_id = record_id_from(params["threadId"], name="threadId")
        title = title_from(params["title"])
        self._assert_request_safe((thread_id, title))
        try:
            thread, event = self._store.rename_thread(
                thread_id,
                title,
                title_source="user",
            )
        except LookupError as error:
            raise InvalidParamsError(str(error)) from error
        return _mutation_outcome(thread.to_wire(), event)

    def archive(self, params: dict[str, Any]) -> CommandOutcome:
        return self._set_archived(params, archived=True)

    def unarchive(self, params: dict[str, Any]) -> CommandOutcome:
        return self._set_archived(params, archived=False)

    def _set_archived(self, params: dict[str, Any], *, archived: bool) -> CommandOutcome:
        method = "thread.archive" if archived else "thread.unarchive"
        if set(params) != {"threadId"}:
            raise InvalidParamsError(f"{method} requires exactly one threadId")
        thread_id = record_id_from(params["threadId"], name="threadId")
        self._assert_request_safe(thread_id)
        try:
            thread, event = self._store.set_thread_archived(thread_id, archived=archived)
        except LookupError as error:
            raise InvalidParamsError(str(error)) from error
        return _mutation_outcome(thread.to_wire(), event)


def _mutation_outcome(thread: JsonObject, event: JournalEvent | None) -> CommandOutcome:
    return CommandOutcome(
        result={
            "thread": thread,
            "changed": event is not None,
            "event": event.to_wire() if event is not None else None,
        },
        events_after_ack=(event,) if event is not None else (),
    )


def title_from(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise InvalidParamsError("title must be a string or null")
    title = value.strip()
    if not title:
        return None
    if len(title) > 200:
        raise InvalidParamsError("title must not exceed 200 characters")
    return title


def client_request_id_from(params: dict[str, Any]) -> str | None:
    value = params.get("clientRequestId")
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 200
        or not _is_valid_utf8(value)
    ):
        raise InvalidParamsError(
            "clientRequestId must be a non-empty string of at most 200 characters"
        )
    return value


def _is_valid_utf8(value: str) -> bool:
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        return False
    return True


def record_id_from(value: object, *, name: str) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > 200
        or value != value.strip()
        or any(ord(character) < 0x20 or ord(character) == 0x7F for character in value)
    ):
        raise InvalidParamsError(f"{name} must be a non-empty valid identifier")
    return value


def workspace_from_wire(value: object) -> WorkspaceSummary | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) != {"id", "name", "kind", "rootUri"}:
        raise InvalidParamsError("workspace requires exactly id, name, kind, and rootUri")
    workspace_id = value["id"]
    name = value["name"]
    kind = value["kind"]
    root_uri = value["rootUri"]
    if not isinstance(kind, str) or kind not in WORKSPACE_KINDS:
        raise InvalidParamsError("workspace kind must be project or managed")
    if not isinstance(workspace_id, str) or not isinstance(name, str):
        raise InvalidParamsError("workspace id and name must be strings")
    workspace_id = workspace_id.strip()
    name = name.strip()
    if not workspace_id or len(workspace_id) > _MAX_WORKSPACE_ID_LENGTH:
        raise InvalidParamsError(
            f"workspace id must be non-empty and at most {_MAX_WORKSPACE_ID_LENGTH} characters"
        )
    if not name or len(name) > _MAX_WORKSPACE_NAME_LENGTH:
        raise InvalidParamsError(
            f"workspace name must be non-empty and at most {_MAX_WORKSPACE_NAME_LENGTH} characters"
        )
    workspace_kind = cast(WorkspaceKind, kind)
    if root_uri is None:
        return WorkspaceSummary(workspace_id, name, workspace_kind, None)
    if not isinstance(root_uri, str) or not root_uri or len(root_uri) > _MAX_WORKSPACE_ROOT_LENGTH:
        raise InvalidParamsError(
            "workspace rootUri must be null or a non-empty string of at most "
            f"{_MAX_WORKSPACE_ROOT_LENGTH} characters"
        )
    root = Path(root_uri)
    if not root.is_absolute() or not root.is_dir():
        raise InvalidParamsError("workspace rootUri must be an existing absolute directory")
    try:
        resolved_root = root.resolve(strict=True)
    except OSError:
        raise InvalidParamsError(
            "workspace rootUri must be an existing absolute directory"
        ) from None
    if not resolved_root.is_dir():
        raise InvalidParamsError("workspace rootUri must be an existing absolute directory")
    return WorkspaceSummary(workspace_id, name, workspace_kind, str(resolved_root))
