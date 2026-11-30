"""Persistent Agent tree lookup and target resolution."""

from __future__ import annotations

from ..agent_identity import AgentThreadSnapshot
from ..storage.store import SqliteRuntimeStore
from .models import AgentControlError


class AgentRegistry:
    def __init__(self, store: SqliteRuntimeStore) -> None:
        self._store = store

    def get(self, thread_id: str) -> AgentThreadSnapshot | None:
        return self._store.agent_thread(thread_id)

    def get_by_client_request_id(
        self,
        client_request_id: str,
    ) -> AgentThreadSnapshot | None:
        thread_id = self._store.agent_thread_id_for_client_request_id(
            client_request_id
        )
        return self.get(thread_id) if thread_id is not None else None

    def list_live(
        self,
        *,
        caller_thread_id: str,
        path_prefix: str | None,
    ) -> tuple[AgentThreadSnapshot, ...]:
        root_id = self._store.agent_root_thread_id(caller_thread_id)
        records = self._store.agent_threads_in_root(
            root_thread_id=root_id,
            include_closed=False,
        )
        if path_prefix is None or not path_prefix.strip():
            return records
        caller = self._store.agent_thread(caller_thread_id)
        caller_path = caller.path if caller is not None else "root"
        prefixes = _path_candidates(caller_path, path_prefix)
        return tuple(
            record
            for record in records
            if any(
                record.path == prefix or record.path.startswith(prefix + "/")
                for prefix in prefixes
            )
        )

    def resolve(
        self,
        *,
        caller_thread_id: str,
        target: str,
        include_closed: bool = False,
    ) -> AgentThreadSnapshot:
        normalized = target.strip()
        if not normalized:
            raise AgentControlError("agent_target_invalid", "Agent target must not be empty")
        root_id = self._store.agent_root_thread_id(caller_thread_id)
        records = self._store.agent_threads_in_root(
            root_thread_id=root_id,
            include_closed=True,
        )
        by_id = {record.thread_id: record for record in records}

        if normalized.startswith("thread_"):
            record = by_id.get(normalized)
            if record is None:
                raise AgentControlError("agent_not_found", "Agent target is not in this tree")
            return self._finish_resolution(
                record,
                caller_thread_id=caller_thread_id,
                include_closed=include_closed,
            )

        caller = self._store.agent_thread(caller_thread_id)
        caller_path = caller.path if caller is not None else "root"
        candidates = set(_path_candidates(caller_path, normalized))
        path_matches = [record for record in records if record.path in candidates]
        if len(path_matches) > 1:
            raise AgentControlError("agent_target_ambiguous", "Agent target path is ambiguous")
        if path_matches:
            return self._finish_resolution(
                path_matches[0],
                caller_thread_id=caller_thread_id,
                include_closed=include_closed,
            )

        folded = normalized.casefold()
        alias_matches = [
            record
            for record in records
            if (record.nickname is not None and record.nickname.casefold() == folded)
            or (record.title is not None and record.title.casefold() == folded)
        ]
        if len(alias_matches) > 1:
            raise AgentControlError(
                "agent_target_ambiguous",
                "Agent nickname or title is ambiguous",
            )
        if alias_matches:
            return self._finish_resolution(
                alias_matches[0],
                caller_thread_id=caller_thread_id,
                include_closed=include_closed,
            )
        raise AgentControlError("agent_not_found", f"Agent target was not found: {normalized}")

    def subtree(self, thread_id: str) -> tuple[AgentThreadSnapshot, ...]:
        return self._store.agent_subtree(thread_id=thread_id, include_closed=True)

    @staticmethod
    def _finish_resolution(
        record: AgentThreadSnapshot,
        *,
        caller_thread_id: str,
        include_closed: bool,
    ) -> AgentThreadSnapshot:
        if record.thread_id == caller_thread_id:
            raise AgentControlError("agent_self_target", "An Agent cannot manage itself")
        if record.closed and not include_closed:
            raise AgentControlError("agent_closed", "Agent is closed")
        return record


def _path_candidates(caller_path: str, value: str) -> tuple[str, ...]:
    cleaned = value.strip().strip("/")
    if not cleaned:
        return ()
    if cleaned == "root" or cleaned.startswith("root/"):
        return (cleaned,)
    candidates: list[str] = []
    if caller_path != "root":
        candidates.append(f"{caller_path}/{cleaned}")
    root_relative = f"root/{cleaned}"
    if root_relative not in candidates:
        candidates.append(root_relative)
    return tuple(candidates)


__all__ = ["AgentRegistry"]
