from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, Self

from ..agent_budget import AgentTreeBudget, AgentTreeBudgetSnapshot
from ..agent_identity import AgentIdentity, AgentThreadSnapshot
from ..agent_notice import AGENT_NOTICE_STATUSES, render_agent_notice_content
from ..attachments import (
    AttachmentRef,
    attachment_refs_to_wire,
    message_attachment_refs,
)
from ..domain import (
    THREAD_TITLE_RENAME_SOURCES,
    ContextItem,
    JournalEvent,
    JsonObject,
    ModelUsage,
    PreparedTurn,
    RecoveryPlan,
    RunDescriptor,
    ThreadSummary,
    UsageSnapshot,
    WorkspaceSummary,
    utc_now,
)
from ..errors import AgentTreeBudgetExceededError, ContextBudgetExceededError
from ..file_changes import MAX_CHANGE_EVENT_BYTES, FileChangeCapture
from ..history_status import FrozenHistoryStatus
from ..json_codec import dumps as json_dumps
from ..json_codec import loads as json_loads
from ..run_input import (
    EMPTY_FROZEN_MEMORY_CONTEXT,
    CompletedProviderStep,
    ContextItemRecord,
    ContextRevision,
    FrozenMemoryContext,
    OmissionRecord,
    PreparedModelStep,
    RunConfig,
    RunConfigTemplate,
    build_context_revision,
    build_step_input,
    canonical_json,
)
from ..security import response_values_contain_protected_value
from ..tools.core import ToolCall
from ..tools.thread_read import MAX_THREAD_READ_CHARS
from .agent_budget import agent_tree_budget_snapshot, insert_agent_tree_budget
from .agent_mailbox import (
    AgentMailboxMessage,
    find_turn_request,
    pending_agent_mailbox_count,
    pending_agent_mailbox_messages,
)
from .agent_mailbox import (
    agent_mailbox_message_by_client_request_id as lookup_agent_mailbox_message,
)
from .agent_threads import (
    active_agent_child_count,
    agent_path_exists,
    agent_subtree,
    agent_thread_id_by_client_request_id,
    agent_thread_record,
    agent_threads_in_root,
    parent_run_id_for_child_run,
    root_thread_id,
)
from .context_history import load_context_for_revision, select_context_revision
from .file_changes import get_file_change, resolve_file_tool_path
from .history_read import (
    MAX_HISTORY_READ_CHARS,
    SettledThreadItem,
    SettledThreadItemCursor,
    read_history_slice,
    read_settled_thread_items_after,
)
from .journal import (
    append_event,
    event_from_row,
    latest_sequence,
    replay_events,
)
from .maintenance import (
    ProjectionRepairReport,
    StateBackupReport,
    StateCheckReport,
    check_state,
    create_state_backup,
    rebuild_projection_tables,
    repair_state_projections,
)
from .processes import project_process
from .projections import (
    apply_event,
    contains_protected_projection_values,
    context_items,
    context_messages,
    find_turn_by_client_request_id,
    get_context_revision,
    get_run,
    get_run_config,
    has_active_runs,
    item_location,
    item_row,
    next_item_ordinal,
    run_status,
    workspace_from_json,
    workspace_to_json,
)
from .schema import initialize_schema, validate_existing_schema
from .session_provenance import (
    SessionItemProvenanceSnapshot,
    capture_session_item_provenance,
    session_item_provenance_is_available,
)
from .thread_catalog import ThreadCatalogPage, list_thread_page
from .thread_history import (
    ThreadMetadata,
    TurnHistoryPage,
    get_thread_metadata,
    list_turn_history_page,
)
from .thread_messaging import thread_has_active_run, thread_send_hop
from .thread_read import read_thread_slice as read_thread_history_slice
from .usage import local_activity_date, read_usage


def _summarize_context_records(
    records: Sequence[ContextItemRecord], *, max_characters: int = 20_000
) -> str:
    lines = ["Earlier context was compacted; verify current state."]
    for record in records:
        content = record.content.replace("\x00", " ").strip()
        if content:
            lines.append(f"[{record.role or record.kind}] {content[:500]}")
    return "\n".join(lines)[:max_characters]


_TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled"})
_SQLITE_MAX_INTEGER = (1 << 63) - 1
_RETAINED_CONTEXT_TOKEN_BUDGET = 64_000


class ContextCompactionRequired(RuntimeError):
    """Raised after a rolled-back deterministic pass needs a Provider summary."""

    def __init__(
        self,
        *,
        records: Sequence[ContextItemRecord],
        omitted_records: Sequence[ContextItemRecord],
        existing_summary: str = "",
    ) -> None:
        super().__init__("semantic context compaction is required")
        self.records = tuple(records)
        self.omitted_records = tuple(omitted_records)
        self.existing_summary = existing_summary


WorkspaceFactory = Callable[[str, str], WorkspaceSummary]


class SqliteRuntimeStore:
    def __init__(self, database_path: Path) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.database_path = database_path
        self._connection = sqlite3.connect(database_path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA foreign_keys = ON")
        self._connection.execute("PRAGMA journal_mode = WAL")
        self._connection.execute("PRAGMA synchronous = NORMAL")
        try:
            initialize_schema(self._connection)
        except BaseException:
            self._connection.close()
            raise

    @classmethod
    def open_existing(cls, database_path: Path, *, read_only: bool) -> Self:
        resolved_path = database_path.resolve()
        mode = "ro" if read_only else "rw"
        connection = sqlite3.connect(f"{resolved_path.as_uri()}?mode={mode}", uri=True)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            validate_existing_schema(connection)
        except BaseException:
            connection.close()
            raise
        instance = cls.__new__(cls)
        instance.database_path = resolved_path
        instance._connection = connection
        return instance

    def close(self) -> None:
        self._connection.close()

    @property
    def in_transaction(self) -> bool:
        """Expose transaction state so cross-database orchestration can assert lock order."""

        return self._connection.in_transaction

    def has_active_runs(self) -> bool:
        return has_active_runs(self._connection)

    def get_file_change(self, thread_id: str, tool_call_item_id: str) -> JsonObject:
        return get_file_change(self._connection, thread_id, tool_call_item_id)

    def resolve_file_tool_path(self, thread_id: str, tool_call_item_id: str) -> str:
        return resolve_file_tool_path(self._connection, thread_id, tool_call_item_id)

    def journal_contains_protected_values(self, protected_values: Sequence[str]) -> bool:
        values = tuple(dict.fromkeys(value for value in protected_values if value))
        if not values:
            return False
        if contains_protected_projection_values(self._connection, values):
            return True

        after_seq = 0
        while True:
            events, latest_seq = replay_events(self._connection, after_seq, 256)
            if any(
                response_values_contain_protected_value(event.to_wire(), values) for event in events
            ):
                return True
            if not events or events[-1].seq >= latest_seq:
                return False
            after_seq = events[-1].seq

    def record_process(self, record: JsonObject) -> JournalEvent:
        run = self.get_run(str(record["runId"]))
        with self._connection:
            project_process(self._connection, record)
            return self._append_event(
                event_type="process.recorded",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                item_id=str(record["itemId"]),
                timestamp=utc_now(),
                payload={"process": record},
            )

    def process_records(self) -> tuple[JsonObject, ...]:
        return tuple(
            json_loads(row[0])
            for row in self._connection.execute(
                "SELECT record_json FROM process_sessions ORDER BY process_id"
            )
        )

    def has_pending_steers(self, run_id: str) -> bool:
        rows = self._connection.execute(
            """SELECT data_json FROM items
               WHERE run_id = ? AND kind = 'message' AND role = 'user'
                 AND status = 'streaming'""",
            (run_id,),
        ).fetchall()
        return any(
            (data := json_loads(str(row["data_json"]))).get("steer") is True
            and data.get("status") == "received"
            for row in rows
        )

    def has_unsettled_processes(self, run_id: str) -> bool:
        return any(
            record.get("background") is not True
            and (
                record.get("state") in {"running", "unknown"}
                or record.get("errorCode") == "start_pending"
            )
            for record in self.process_records()
            if record.get("runId") == run_id
        )

    def requires_completion_check(self, run_id: str) -> bool:
        calls = self._connection.execute(
            """SELECT data_json FROM items
               WHERE run_id = ? AND kind = 'tool_call'""",
            (run_id,),
        ).fetchall()
        results = {
            str(data.get("callId")): data.get("result")
            for row in self._connection.execute(
                "SELECT data_json FROM items WHERE run_id = ? AND kind = 'tool_result'",
                (run_id,),
            )
            if isinstance(data := json_loads(str(row["data_json"])), dict)
        }
        settled_process_ids = {
            str(result.get("processId"))
            for result in results.values()
            if isinstance(result, dict) and result.get("state") in {"exited", "terminated"}
        }
        for row in calls:
            data = json_loads(str(row["data_json"]))
            tool_name = data.get("toolName")
            result = results.get(str(data.get("callId")))
            if not isinstance(result, dict):
                return True
            if tool_name in {"write", "edit"} and result.get("verified") is not True:
                return True
            if tool_name in {"process_start", "process_wait", "process_stop"}:
                if result.get("background") is True:
                    continue
                process_id = str(result.get("processId"))
                if process_id not in settled_process_ids:
                    return True
        return False

    def latest_assistant_content(self, run_id: str) -> str:
        row = self._connection.execute(
            """SELECT content FROM items
               WHERE run_id = ? AND kind = 'message' AND role = 'assistant'
                 AND status = 'completed'
               ORDER BY ordinal DESC LIMIT 1""",
            (run_id,),
        ).fetchone()
        if row is None or not isinstance(row["content"], str):
            raise RuntimeError("completion check candidate is unavailable")
        return str(row["content"])

    def final_assistant_message_for_run(self, run_id: str) -> str | None:
        """Return the newest completed assistant message of one Run."""

        row = self._connection.execute(
            """SELECT content FROM items
               WHERE run_id = ? AND kind = 'message' AND role = 'assistant'
                 AND status = 'completed'
               ORDER BY ordinal DESC LIMIT 1""",
            (run_id,),
        ).fetchone()
        if row is None or not isinstance(row["content"], str):
            return None
        return str(row["content"])

    def final_assistant_message(self, thread_id: str) -> str | None:
        """Return the newest completed assistant message of a Thread."""

        row = self._connection.execute(
            """SELECT i.content FROM items AS i
               JOIN turns AS t ON t.id = i.turn_id
               WHERE t.thread_id = ? AND i.kind = 'message' AND i.role = 'assistant'
                 AND i.status = 'completed'
               ORDER BY t.ordinal DESC, i.ordinal DESC LIMIT 1""",
            (thread_id,),
        ).fetchone()
        if row is None or not isinstance(row["content"], str):
            return None
        return str(row["content"])

    def create_thread(
        self,
        title: str | None,
        *,
        workspace: WorkspaceSummary | None = None,
        managed_workspace: WorkspaceFactory | None = None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> tuple[ThreadSummary, JournalEvent]:
        thread, event, _created = self._create_thread(
            title,
            workspace=workspace,
            managed_workspace=managed_workspace,
            client_request_id=None,
            origin=origin,
            agent=agent,
        )
        return thread, event

    def create_thread_once(
        self,
        title: str | None,
        client_request_id: str,
        *,
        workspace: WorkspaceSummary | None = None,
        managed_workspace: WorkspaceFactory | None = None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> tuple[ThreadSummary, JournalEvent, bool]:
        return self._create_thread(
            title,
            workspace=workspace,
            managed_workspace=managed_workspace,
            client_request_id=client_request_id,
            origin=origin,
            agent=agent,
        )

    def _create_thread(
        self,
        title: str | None,
        *,
        workspace: WorkspaceSummary | None,
        managed_workspace: WorkspaceFactory | None,
        client_request_id: str | None,
        origin: str = "user",
        agent: AgentIdentity | None = None,
    ) -> tuple[ThreadSummary, JournalEvent, bool]:
        if origin not in {"user", "agent"}:
            raise ValueError("thread origin must be user or agent")
        if agent is not None and origin != "agent":
            raise ValueError("only agent threads carry an agent identity")
        tree_budget = AgentTreeBudget.from_environment() if agent is None else None
        if client_request_id is not None:
            existing = self._connection.execute(
                """
                SELECT id, title, default_branch_id, workspace_json, created_at, updated_at,
                       archived_at, origin, parent_thread_id, agent_parent_run_id,
                       agent_path, agent_depth, agent_role, agent_nickname
                FROM threads WHERE client_request_id = ?
                """,
                (client_request_id,),
            ).fetchone()
            if existing is not None:
                existing_workspace = workspace_from_json(existing["workspace_json"])
                expected_workspace = workspace
                if managed_workspace is not None:
                    expected_workspace = managed_workspace(
                        str(existing["id"]), str(existing["created_at"])
                    )
                existing_identity = (
                    AgentIdentity(
                        parent_run_id=str(existing["agent_parent_run_id"]),
                        parent_thread_id=str(existing["parent_thread_id"]),
                        path=str(existing["agent_path"]),
                        depth=int(existing["agent_depth"]),
                        role=existing["agent_role"],
                        nickname=existing["agent_nickname"],
                    )
                    if existing["agent_path"] is not None
                    else None
                )
                if (
                    existing["title"] != title
                    or existing_workspace != expected_workspace
                    or existing["origin"] != origin
                    or existing_identity != agent
                ):
                    raise LookupError(
                        "clientRequestId was already used with different thread.create parameters"
                    )
                event_row = self._connection.execute(
                    """
                    SELECT seq, schema_version, event_type, thread_id, branch_id, turn_id, run_id,
                           item_id,
                           created_at, payload_json
                    FROM events
                    WHERE event_type = 'thread.created' AND thread_id = ?
                    ORDER BY seq
                    LIMIT 1
                    """,
                    (existing["id"],),
                ).fetchone()
                if event_row is None:
                    raise RuntimeError("idempotent thread is missing its creation event")
                return (
                    ThreadSummary(
                        id=str(existing["id"]),
                        title=existing["title"],
                        default_branch_id=str(existing["default_branch_id"]),
                        workspace=existing_workspace,
                        created_at=str(existing["created_at"]),
                        updated_at=str(existing["updated_at"]),
                        archived_at=existing["archived_at"],
                    ),
                    event_from_row(event_row),
                    False,
                )

        thread_id = f"thread_{uuid.uuid4().hex}"
        branch_id = f"branch_{uuid.uuid4().hex}"
        timestamp = utc_now()
        if managed_workspace is not None:
            workspace = managed_workspace(thread_id, timestamp)
        thread = ThreadSummary(
            id=thread_id,
            title=title,
            default_branch_id=branch_id,
            workspace=workspace,
            created_at=timestamp,
            updated_at=timestamp,
            archived_at=None,
        )
        payload: dict[str, Any] = {
            "thread": thread.to_wire(),
            "branch": {
                "id": branch_id,
                "threadId": thread_id,
                "createdAt": timestamp,
                "isDefault": True,
            },
        }
        payload["origin"] = origin
        if agent is not None:
            payload["agent"] = agent.to_wire()
        if tree_budget is not None:
            payload["agentTreeBudget"] = tree_budget.to_wire()
        if client_request_id is not None:
            payload["clientRequestId"] = client_request_id
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO threads(
                    id, title, title_source, default_branch_id, workspace_json,
                    created_at, updated_at, client_request_id, origin, parent_thread_id,
                    agent_parent_run_id, agent_path, agent_depth, agent_role,
                    agent_nickname
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    thread_id,
                    title,
                    # A title supplied at creation is a client placeholder: the
                    # Thread title service may replace it with a model title.
                    "provisional" if title is not None else None,
                    branch_id,
                    workspace_to_json(workspace),
                    timestamp,
                    timestamp,
                    client_request_id,
                    origin,
                    agent.parent_thread_id if agent is not None else None,
                    agent.parent_run_id if agent is not None else None,
                    agent.path if agent is not None else None,
                    agent.depth if agent is not None else None,
                    agent.role if agent is not None else None,
                    agent.nickname if agent is not None else None,
                ),
            )
            self._connection.execute(
                """
                INSERT INTO branches(id, thread_id, created_at, is_default)
                VALUES (?, ?, ?, 1)
                """,
                (branch_id, thread_id, timestamp),
            )
            if tree_budget is not None:
                insert_agent_tree_budget(
                    self._connection,
                    root_thread_id=thread_id,
                    budget=tree_budget,
                    created_at=timestamp,
                )
            event = self._append_event(
                event_type="thread.created",
                thread_id=thread_id,
                branch_id=branch_id,
                payload=payload,
                timestamp=timestamp,
            )
        return thread, event, True

    def list_thread_page(
        self,
        *,
        cursor: str | None,
        limit: int,
        archived: bool = False,
    ) -> ThreadCatalogPage:
        return list_thread_page(
            self._connection,
            cursor=cursor,
            limit=limit,
            archived=archived,
        )

    def agent_identity(self, thread_id: str) -> AgentIdentity | None:
        """Tree identity of an agent Thread; user Threads have none."""
        row = self._connection.execute(
            """
            SELECT parent_thread_id, agent_parent_run_id, agent_path, agent_depth,
                   agent_role, agent_nickname
            FROM threads WHERE id = ?
            """,
            (thread_id,),
        ).fetchone()
        if row is None:
            raise LookupError("thread does not exist")
        if row["agent_path"] is None:
            return None
        return AgentIdentity(
            parent_run_id=str(row["agent_parent_run_id"]),
            parent_thread_id=str(row["parent_thread_id"]),
            path=str(row["agent_path"]),
            depth=int(row["agent_depth"]),
            role=row["agent_role"],
            nickname=row["agent_nickname"],
        )

    def agent_thread(self, thread_id: str) -> AgentThreadSnapshot | None:
        return agent_thread_record(self._connection, thread_id)

    def agent_thread_id_for_client_request_id(
        self,
        client_request_id: str,
    ) -> str | None:
        return agent_thread_id_by_client_request_id(
            self._connection,
            client_request_id,
        )

    def agent_root_thread_id(self, thread_id: str) -> str:
        return root_thread_id(self._connection, thread_id)

    def active_agent_child_count(self, parent_run_id: str) -> int:
        return active_agent_child_count(self._connection, parent_run_id)

    def agent_parent_run_id_for_child_run(self, child_run_id: str) -> str | None:
        return parent_run_id_for_child_run(self._connection, child_run_id)

    def agent_threads_in_root(
        self,
        *,
        root_thread_id: str,
        include_closed: bool,
    ) -> tuple[AgentThreadSnapshot, ...]:
        return agent_threads_in_root(
            self._connection,
            root_thread_id=root_thread_id,
            include_closed=include_closed,
        )

    def agent_subtree(
        self,
        *,
        thread_id: str,
        include_closed: bool,
    ) -> tuple[AgentThreadSnapshot, ...]:
        return agent_subtree(
            self._connection,
            thread_id=thread_id,
            include_closed=include_closed,
        )

    def agent_path_exists(self, path: str) -> bool:
        return agent_path_exists(self._connection, path)

    def unique_agent_path(self, path: str) -> str:
        candidate = path
        suffix = 2
        while self.agent_path_exists(candidate):
            parent, _, segment = path.rpartition("/")
            suffix_text = f"-{suffix}"
            candidate = f"{parent}/{segment[: 40 - len(suffix_text)].rstrip('-')}{suffix_text}"
            suffix += 1
        return candidate

    def get_thread(self, thread_id: str) -> ThreadMetadata:
        return get_thread_metadata(self._connection, thread_id=thread_id)

    def rename_thread(
        self,
        thread_id: str,
        title: str | None,
        *,
        title_source: str = "user",
    ) -> tuple[ThreadSummary, JournalEvent | None]:
        """Rename a Thread and record where the title came from.

        ``user`` renames are explicit client intent and are never replaced by a
        generated title; ``auto`` renames come from the title service and are
        dropped when the Thread already owns a user title.
        """

        if title_source not in THREAD_TITLE_RENAME_SOURCES:
            raise ValueError("title_source must be user or auto")
        current = self.get_thread(thread_id).thread
        if title_source == "auto" and self.thread_title_source(thread_id) == "user":
            return current, None
        if current.title == title:
            return current, None
        timestamp = utc_now()
        updated = ThreadSummary(
            id=current.id,
            title=title,
            default_branch_id=current.default_branch_id,
            workspace=current.workspace,
            created_at=current.created_at,
            updated_at=timestamp,
            archived_at=current.archived_at,
        )
        with self._connection:
            self._connection.execute(
                """
                UPDATE threads
                SET title = ?, title_source = ?, updated_at = ?
                WHERE id = ?
                """,
                (title, title_source, timestamp, thread_id),
            )
            event = self._append_event(
                event_type="thread.renamed",
                thread_id=thread_id,
                branch_id=current.default_branch_id,
                timestamp=timestamp,
                payload={"thread": updated.to_wire(), "titleSource": title_source},
            )
        return updated, event

    def thread_title_source(self, thread_id: str) -> str | None:
        """Return the recorded provenance of one Thread title."""

        row = self._connection.execute(
            "SELECT title_source FROM threads WHERE id = ?",
            (thread_id,),
        ).fetchone()
        if row is None:
            raise LookupError("thread was not found")
        return row["title_source"]

    def is_thread_first_run(self, run_id: str) -> bool:
        """Return whether a Run is the earliest Run of its Thread."""

        row = self._connection.execute(
            """
            SELECT runs.created_at, turns.thread_id
            FROM runs JOIN turns ON turns.id = runs.turn_id
            WHERE runs.id = ?
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise LookupError("run was not found")
        earlier = self._connection.execute(
            """
            SELECT 1
            FROM runs JOIN turns ON turns.id = runs.turn_id
            WHERE turns.thread_id = ?
              AND runs.id != ?
              AND (runs.created_at < ? OR (runs.created_at = ? AND runs.id < ?))
            LIMIT 1
            """,
            (row["thread_id"], run_id, row["created_at"], row["created_at"], run_id),
        ).fetchone()
        return earlier is None

    def set_thread_archived(
        self,
        thread_id: str,
        *,
        archived: bool,
    ) -> tuple[ThreadSummary, JournalEvent | None]:
        current = self.get_thread(thread_id).thread
        if (current.archived_at is not None) is archived:
            return current, None
        timestamp = utc_now()
        if archived:
            active = self._connection.execute(
                """
                SELECT 1
                FROM runs r
                JOIN turns t ON t.id = r.turn_id
                WHERE t.thread_id = ? AND r.status IN ('queued', 'running')
                LIMIT 1
                """,
                (thread_id,),
            ).fetchone()
            if active is not None:
                raise LookupError("thread with an active run cannot be archived")
        updated = ThreadSummary(
            id=current.id,
            title=current.title,
            default_branch_id=current.default_branch_id,
            workspace=current.workspace,
            created_at=current.created_at,
            updated_at=timestamp,
            archived_at=timestamp if archived else None,
        )
        event_type = "thread.archived" if archived else "thread.unarchived"
        with self._connection:
            self._connection.execute(
                "UPDATE threads SET archived_at = ?, updated_at = ? WHERE id = ?",
                (updated.archived_at, timestamp, thread_id),
            )
            event = self._append_event(
                event_type=event_type,
                thread_id=thread_id,
                branch_id=current.default_branch_id,
                timestamp=timestamp,
                payload={"thread": updated.to_wire()},
            )
        return updated, event

    def list_turn_page(
        self,
        *,
        thread_id: str,
        branch_id: str,
        cursor: str | None,
        limit: int,
    ) -> TurnHistoryPage:
        return list_turn_history_page(
            self._connection,
            thread_id=thread_id,
            branch_id=branch_id,
            cursor=cursor,
            limit=limit,
        )

    def find_turn_by_client_request_id(
        self,
        *,
        thread_id: str,
        branch_id: str,
        content: str,
        provider_id: str,
        model_id: str,
        client_request_id: str,
        attachments: Sequence[AttachmentRef] = (),
    ) -> PreparedTurn | None:
        return find_turn_by_client_request_id(
            self._connection,
            thread_id=thread_id,
            branch_id=branch_id,
            content=content,
            provider_id=provider_id,
            attachments=attachments,
            model_id=model_id,
            client_request_id=client_request_id,
        )

    def prepare_turn(
        self,
        *,
        thread_id: str,
        branch_id: str,
        content: str,
        run_config_template: RunConfigTemplate,
        client_request_id: str | None = None,
        user_item_data: dict[str, Any] | None = None,
        attachments: Sequence[AttachmentRef] = (),
        agent_mailbox_message_ids: Sequence[str] = (),
    ) -> PreparedTurn:
        provider_id = run_config_template.provider.provider_id
        model_id = run_config_template.provider.model_id
        if client_request_id is not None:
            existing = self.find_turn_by_client_request_id(
                thread_id=thread_id,
                branch_id=branch_id,
                content=content,
                provider_id=provider_id,
                model_id=model_id,
                client_request_id=client_request_id,
                attachments=attachments,
            )
            if existing is not None:
                return existing

        mailbox_message_ids = tuple(agent_mailbox_message_ids)
        if mailbox_message_ids:
            if client_request_id is None:
                raise ValueError("Agent mailbox consumption requires a client request ID")
            if any(
                not isinstance(message_id, str) or not message_id
                for message_id in mailbox_message_ids
            ) or len(set(mailbox_message_ids)) != len(mailbox_message_ids):
                raise ValueError("Agent mailbox message IDs are invalid")
        item_data = dict(user_item_data) if user_item_data is not None else {}
        if mailbox_message_ids:
            item_data["agentMailboxMessageIds"] = list(mailbox_message_ids)
        owner = self._connection.execute(
            """
            SELECT t.archived_at, t.workspace_json
            FROM branches b
            JOIN threads t ON t.id = b.thread_id
            WHERE b.id = ? AND b.thread_id = ?
            """,
            (branch_id, thread_id),
        ).fetchone()
        if owner is None:
            raise LookupError("thread or branch was not found")
        if owner["archived_at"] is not None:
            raise LookupError("thread is archived")

        ordinal = int(
            self._connection.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM turns WHERE branch_id = ?",
                (branch_id,),
            ).fetchone()[0]
        )
        turn_id = f"turn_{uuid.uuid4().hex}"
        run_id = f"run_{uuid.uuid4().hex}"
        user_item_id = f"item_{uuid.uuid4().hex}"
        timestamp = utc_now()
        workspace = workspace_from_json(owner["workspace_json"])
        run_config = RunConfig.from_template(
            run_config_template,
            user_item_id=user_item_id,
            thread_id=thread_id,
            branch_id=branch_id,
            turn_id=turn_id,
            run_id=run_id,
            workspace=workspace,
        )
        turn_payload = {
            "id": turn_id,
            "threadId": thread_id,
            "branchId": branch_id,
            "ordinal": ordinal,
            "status": "queued",
            "createdAt": timestamp,
            "updatedAt": timestamp,
        }
        run_payload = {
            "id": run_id,
            "turnId": turn_id,
            "providerId": provider_id,
            "modelId": model_id,
            "executionPolicy": run_config.execution_policy,
            "status": "queued",
            "createdAt": timestamp,
            "settledAt": None,
            "skills": [skill.to_wire() for skill in run_config.skills],
        }
        if client_request_id is not None:
            run_payload["clientRequestId"] = client_request_id
        if attachments:
            item_data["attachments"] = attachment_refs_to_wire(attachments)
        item_payload = self._item_payload(
            item_id=user_item_id,
            turn_id=turn_id,
            run_id=run_id,
            ordinal=1,
            kind="message",
            role="user",
            status="completed",
            content=content,
            data=item_data,
            created_at=timestamp,
            updated_at=timestamp,
        )

        with self._connection:
            self._connection.execute(
                """
                INSERT INTO turns(id, thread_id, branch_id, ordinal, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'queued', ?, ?)
                """,
                (turn_id, thread_id, branch_id, ordinal, timestamp, timestamp),
            )
            self._connection.execute(
                """
                INSERT INTO runs(
                    id, turn_id, provider_id, model_id, execution_policy, status,
                    created_at, client_request_id
                ) VALUES (?, ?, ?, ?, ?, 'queued', ?, ?)
                """,
                (
                    run_id,
                    turn_id,
                    provider_id,
                    model_id,
                    run_config.execution_policy,
                    timestamp,
                    client_request_id,
                ),
            )
            self._connection.execute(
                """
                INSERT INTO items(
                    id, turn_id, run_id, ordinal, kind, role, status, content,
                    created_at, updated_at, data_json
                ) VALUES (?, ?, ?, 1, 'message', 'user', 'completed', ?, ?, ?, ?)
                """,
                (
                    user_item_id,
                    turn_id,
                    run_id,
                    content,
                    timestamp,
                    timestamp,
                    json_dumps(item_data, separators=(",", ":"), ensure_ascii=False),
                ),
            )
            self._connection.execute(
                """
                INSERT INTO run_configs(
                    run_id, config_json
                ) VALUES (?, ?)
                """,
                (
                    run_id,
                    canonical_json(run_config.to_wire()),
                ),
            )
            self._connection.execute(
                "UPDATE threads SET updated_at = ? WHERE id = ?",
                (timestamp, thread_id),
            )
            user_event = self._append_event(
                event_type="item.completed",
                thread_id=thread_id,
                branch_id=branch_id,
                turn_id=turn_id,
                run_id=run_id,
                item_id=user_item_id,
                timestamp=timestamp,
                payload={
                    "turn": turn_payload,
                    "run": run_payload,
                    "item": item_payload,
                    "runConfig": run_config.to_wire(),
                    **(
                        {"clientRequestId": client_request_id}
                        if client_request_id is not None
                        else {}
                    ),
                },
            )
            queued_event = self._append_event(
                event_type="run.state_changed",
                thread_id=thread_id,
                branch_id=branch_id,
                turn_id=turn_id,
                run_id=run_id,
                timestamp=timestamp,
                payload={"status": "queued"},
            )
            consumed_events: tuple[JournalEvent, ...] = ()
            if mailbox_message_ids:
                consumed_event = self._append_event(
                    event_type="agent.message_consumed",
                    thread_id=thread_id,
                    branch_id=branch_id,
                    turn_id=turn_id,
                    run_id=run_id,
                    timestamp=timestamp,
                    payload={
                        "messageIds": list(mailbox_message_ids),
                        "followupClientRequestId": client_request_id,
                    },
                )
                apply_event(self._connection, consumed_event)
                consumed_events = (consumed_event,)
        return PreparedTurn(
            turn_id=turn_id,
            run_id=run_id,
            thread_id=thread_id,
            branch_id=branch_id,
            initial_events=(user_event, queued_event, *consumed_events),
            newly_created=True,
        )

    def get_run(self, run_id: str) -> RunDescriptor:
        return get_run(self._connection, run_id)

    def get_run_config(self, run_id: str) -> RunConfig:
        return get_run_config(self._connection, run_id)

    def get_submission_user_content(self, run_id: str) -> str:
        """Read only the frozen Run's original User Item for deterministic retrieval."""

        frame = get_run_config(self._connection, run_id)
        row = self._connection.execute(
            """
            SELECT turn_id, run_id, kind, role, status, content
            FROM items
            WHERE id = ?
            """,
            (frame.user_item_id,),
        ).fetchone()
        if (
            row is None
            or row["turn_id"] != frame.turn_id
            or row["run_id"] != frame.run_id
            or row["kind"] != "message"
            or row["role"] != "user"
            or row["status"] != "completed"
            or not isinstance(row["content"], str)
        ):
            raise RuntimeError("Run submission User Item is unavailable")
        return str(row["content"])

    def run_status(self, run_id: str) -> str:
        return run_status(self._connection, run_id)

    def latest_run_id_for_thread(self, thread_id: str) -> str:
        row = self._connection.execute(
            """
            SELECT r.id
            FROM runs r JOIN turns t ON t.id = r.turn_id
            WHERE t.thread_id = ?
            ORDER BY t.ordinal DESC, r.created_at DESC, r.id DESC
            LIMIT 1
            """,
            (thread_id,),
        ).fetchone()
        if row is None:
            raise LookupError("thread has no Run")
        return str(row["id"])

    def record_agent_notice(
        self,
        child_run_id: str,
        status: str,
        *,
        parent_run_id: str | None = None,
    ) -> JournalEvent | None:
        """Project one terminal child Run into a model-visible parent notice."""

        if status not in AGENT_NOTICE_STATUSES:
            raise ValueError("Agent notice status is invalid")
        child_run = self.get_run(child_run_id)
        child_identity = self.agent_identity(child_run.thread_id)
        if child_identity is None:
            return None
        if parent_run_id is None:
            parent_run_id = self.agent_parent_run_id_for_child_run(child_run_id)
        existing = self._connection.execute(
            "SELECT 1 FROM agent_notices WHERE child_run_id = ?",
            (child_run_id,),
        ).fetchone()
        if existing is not None:
            return None
        child_thread = self._connection.execute(
            "SELECT title FROM threads WHERE id = ?",
            (child_run.thread_id,),
        ).fetchone()
        parent_turn: dict[str, str] | None = None
        if parent_run_id is not None:
            try:
                parent_run = self.get_run(parent_run_id)
            except LookupError:
                parent_run = None
            if (
                parent_run is not None
                and parent_run.thread_id == child_identity.parent_thread_id
            ):
                parent_turn = {
                    "id": parent_run.turn_id,
                    "branch_id": parent_run.branch_id,
                }
        if parent_turn is None:
            row = self._connection.execute(
                """
                SELECT id, branch_id
                FROM turns
                WHERE thread_id = ?
                ORDER BY ordinal DESC
                LIMIT 1
                """,
                (child_identity.parent_thread_id,),
            ).fetchone()
            if row is not None:
                parent_turn = {"id": str(row["id"]), "branch_id": str(row["branch_id"])}
        run_row = self._connection.execute(
            "SELECT status, reason_code FROM runs WHERE id = ?",
            (child_run_id,),
        ).fetchone()
        if child_thread is None or parent_turn is None or run_row is None:
            return None
        actual_status = str(run_row["status"])
        if actual_status != status:
            raise RuntimeError("Agent notice status does not match the settled Run")
        if status == "completed":
            summary = (
                self.final_assistant_message_for_run(child_run_id)
                or "Agent completed without a final message."
            )
        elif status == "failed":
            reason = run_row["reason_code"]
            summary = (
                f"Agent failed ({reason})." if reason else "Agent failed."
            )
        else:
            summary = "Agent was cancelled."
        child_title = str(child_thread["title"] or child_identity.nickname or child_identity.path)
        content = render_agent_notice_content(
            task_name=child_identity.path,
            child_thread_id=child_run.thread_id,
            child_title=child_title,
            status=status,
            summary=summary,
        )
        timestamp = utc_now()
        with self._connection:
            event = self._append_event(
                event_type="agent.notice",
                thread_id=child_identity.parent_thread_id,
                branch_id=parent_turn["branch_id"],
                turn_id=parent_turn["id"],
                timestamp=timestamp,
                payload={
                    "childThreadId": child_run.thread_id,
                    "childRunId": child_run_id,
                    "childTitle": child_title,
                    "taskName": child_identity.path,
                    "status": status,
                    "summary": summary,
                    "content": content,
                },
            )
            apply_event(self._connection, event)
        return event

    def thread_has_active_run(self, thread_id: str) -> bool:
        """Whether the Thread still owns a queued or running Run."""

        return thread_has_active_run(self._connection, thread_id)

    def find_turn_request_by_client_request_id(
        self,
        client_request_id: str,
    ) -> tuple[PreparedTurn, dict[str, Any]] | None:
        return find_turn_request(self._connection, client_request_id)

    def agent_mailbox_message_by_client_request_id(
        self,
        client_request_id: str,
    ) -> AgentMailboxMessage | None:
        return lookup_agent_mailbox_message(self._connection, client_request_id)

    def queue_agent_message(
        self,
        *,
        target_thread_id: str,
        source_thread_id: str,
        source_task_name: str,
        content: str,
        client_request_id: str,
    ) -> tuple[AgentMailboxMessage, JournalEvent | None, int]:
        existing = lookup_agent_mailbox_message(
            self._connection,
            client_request_id,
        )
        if existing is not None:
            if (
                existing.target_thread_id != target_thread_id
                or existing.source_thread_id != source_thread_id
                or existing.source_task_name != source_task_name
                or existing.content != content
            ):
                raise ValueError(
                    "Message request ID was already used with different parameters"
                )
            return (
                existing,
                None,
                pending_agent_mailbox_count(self._connection, target_thread_id),
            )

        target = self._connection.execute(
            "SELECT default_branch_id FROM threads WHERE id = ?",
            (target_thread_id,),
        ).fetchone()
        source = self._connection.execute(
            "SELECT 1 FROM threads WHERE id = ?",
            (source_thread_id,),
        ).fetchone()
        if target is None or source is None:
            raise LookupError("Agent Thread was not found")
        timestamp = utc_now()
        message_id = f"mailbox_{uuid.uuid4().hex}"
        with self._connection:
            event = self._append_event(
                event_type="agent.message_queued",
                thread_id=target_thread_id,
                branch_id=str(target["default_branch_id"]),
                timestamp=timestamp,
                payload={
                    "messageId": message_id,
                    "sourceThreadId": source_thread_id,
                    "sourceTaskName": source_task_name,
                    "content": content,
                    "clientRequestId": client_request_id,
                },
            )
            apply_event(self._connection, event)
        queued = lookup_agent_mailbox_message(
            self._connection,
            client_request_id,
        )
        if queued is None:
            raise RuntimeError("queued Agent message is missing its projection")
        return (
            queued,
            event,
            pending_agent_mailbox_count(self._connection, target_thread_id),
        )

    def pending_agent_mailbox_messages(
        self,
        target_thread_id: str,
    ) -> tuple[AgentMailboxMessage, ...]:
        return pending_agent_mailbox_messages(self._connection, target_thread_id)

    def pending_agent_mailbox_count(self, target_thread_id: str) -> int:
        return pending_agent_mailbox_count(self._connection, target_thread_id)

    def agent_tree_budget_snapshot(
        self,
        thread_id: str,
        *,
        now: str | None = None,
    ) -> AgentTreeBudgetSnapshot:
        return agent_tree_budget_snapshot(
            self._connection,
            thread_id=thread_id,
            now=now,
        )

    def assert_agent_tree_budget(
        self,
        run_id: str,
        *,
        phase: str,
        after_usage: bool = False,
    ) -> None:
        if phase not in {"model_call", "spawn", "followup"}:
            raise ValueError("Agent tree budget phase is invalid")
        row = self._connection.execute(
            """
            SELECT turn.thread_id
            FROM runs run JOIN turns turn ON turn.id = run.turn_id
            WHERE run.id = ?
            """,
            (run_id,),
        ).fetchone()
        if row is None:
            raise LookupError("Run was not found")
        snapshot = self.agent_tree_budget_snapshot(str(row["thread_id"]))
        budget = snapshot.budget
        resources = snapshot.resources
        checks: list[tuple[str, int | None, int, bool]] = []
        if budget.max_total_tokens is not None:
            checks.append(
                (
                    "total_tokens",
                    budget.max_total_tokens,
                    resources.total_tokens,
                    resources.total_tokens > budget.max_total_tokens
                    if after_usage
                    else resources.total_tokens >= budget.max_total_tokens,
                )
            )
        if not after_usage and budget.max_model_calls is not None:
            checks.append(
                (
                    "model_calls",
                    budget.max_model_calls,
                    resources.model_calls,
                    resources.model_calls >= budget.max_model_calls,
                )
            )
        if budget.max_wall_seconds is not None:
            checks.append(
                (
                    "wall_seconds",
                    budget.max_wall_seconds,
                    resources.elapsed_seconds,
                    resources.elapsed_seconds >= budget.max_wall_seconds,
                )
            )
        if phase in {"spawn", "followup"} and budget.max_active_agents is not None:
            checks.append(
                (
                    "active_agents",
                    budget.max_active_agents,
                    resources.active_agent_count,
                    resources.active_agent_count >= budget.max_active_agents,
                )
            )
        for kind, limit, observed, exceeded in checks:
            if exceeded and limit is not None:
                raise AgentTreeBudgetExceededError(kind, limit, observed)

    def thread_send_hop(self, run_id: str) -> int:
        """Read the cross-session hop count recorded for one Run."""

        return thread_send_hop(self._connection, run_id)

    def context_messages(
        self,
        branch_id: str,
        *,
        through_turn_id: str,
    ) -> list[tuple[str, str]]:
        return context_messages(self._connection, branch_id, through_turn_id=through_turn_id)

    def context_items(
        self,
        branch_id: str,
        *,
        through_turn_id: str,
    ) -> list[ContextItem]:
        return context_items(self._connection, branch_id, through_turn_id=through_turn_id)

    def read_history_slice(
        self,
        *,
        thread_id: str,
        item_id: str,
        before: int = 10,
        after: int = 10,
        max_chars: int = MAX_HISTORY_READ_CHARS,
    ) -> JsonObject:
        """Read a bounded, settled history slice without mutating the store."""

        return read_history_slice(
            self._connection,
            thread_id=thread_id,
            item_id=item_id,
            before=before,
            after=after,
            max_chars=max_chars,
        )

    def read_settled_thread_items_after(
        self,
        *,
        thread_id: str,
        after: SettledThreadItemCursor | None,
        limit: int,
    ) -> tuple[SettledThreadItem, ...]:
        """Read settled conversation Items after a persisted cursor."""

        return read_settled_thread_items_after(
            self._connection,
            thread_id=thread_id,
            after=after,
            limit=limit,
        )

    def list_threads_for_model(self, *, archived: bool, limit: int) -> JsonObject:
        """List Threads in the compact shape exposed by the thread_list Tool."""

        page = self.list_thread_page(cursor=None, limit=limit, archived=archived)
        return {
            "threads": [
                {
                    "id": thread.id,
                    "title": thread.title,
                    "updatedAt": thread.updated_at,
                    "archived": thread.archived_at is not None,
                }
                for thread in page.threads
            ],
            "hasMore": page.has_more,
        }

    def read_thread_slice(
        self,
        *,
        thread_id: str,
        item_id: str | None = None,
        before: int = 10,
        after: int = 10,
        max_chars: int = MAX_THREAD_READ_CHARS,
    ) -> JsonObject:
        """Read a bounded slice of another Thread without mutating the store."""

        return read_thread_history_slice(
            self._connection,
            thread_id=thread_id,
            item_id=item_id,
            before=before,
            after=after,
            max_chars=max_chars,
        )

    def capture_session_item_provenance(
        self,
        item_id: str,
    ) -> SessionItemProvenanceSnapshot:
        return capture_session_item_provenance(self._connection, item_id)

    def session_item_provenance_is_available(
        self,
        expected: SessionItemProvenanceSnapshot,
    ) -> bool:
        return session_item_provenance_is_available(self._connection, expected)

    def memory_tool_run_scope(self, run_id: str) -> tuple[str, str | None]:
        """Resolve the trusted Memory tool scope of one Run.

        Returns the User Item that triggered the Run and the Run Workspace ID
        (or ``None``), so model-supplied arguments can never retarget the
        provenance source or the Workspace Memory key.
        """

        try:
            config = self.get_run_config(run_id)
        except RuntimeError as error:
            raise LookupError("Run scope is unavailable") from error
        return (
            config.user_item_id,
            config.workspace.id if config.workspace is not None else None,
        )

    def mark_run_running(self, run_id: str) -> JournalEvent:
        run = self.get_run(run_id)
        timestamp = utc_now()
        with self._connection:
            updated = self._connection.execute(
                """
                UPDATE runs SET status = 'running', started_at = ?
                WHERE id = ? AND status = 'queued' AND started_at IS NULL
                """,
                (timestamp, run_id),
            )
            if updated.rowcount != 1:
                raise RuntimeError("run cannot transition to running")
            self._connection.execute(
                "UPDATE turns SET status = 'running', updated_at = ? WHERE id = ?",
                (timestamp, run.turn_id),
            )
            return self._append_event(
                event_type="run.state_changed",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                timestamp=timestamp,
                payload={"status": "running"},
            )

    def prepare_model_step(
        self,
        run_id: str,
        *,
        step_ordinal: int,
        memory_context: FrozenMemoryContext = EMPTY_FROZEN_MEMORY_CONTEXT,
        semantic_compaction: bool = False,
        compaction_summary: str | None = None,
        compaction_omitted_item_ids: Sequence[str] | None = None,
    ) -> PreparedModelStep:
        if not isinstance(step_ordinal, int) or isinstance(step_ordinal, bool) or step_ordinal < 1:
            raise ValueError("model Step ordinal must be a positive integer")
        pre_events: list[JournalEvent] = []
        with self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            pre_events.extend(
                self._mark_received_steers_processed_in_transaction(run_id, step_ordinal)
            )
            return self._prepare_model_step_in_transaction(
                run_id,
                step_ordinal=step_ordinal,
                memory_context=memory_context,
                semantic_compaction=semantic_compaction,
                compaction_summary=compaction_summary,
                compaction_omitted_item_ids=compaction_omitted_item_ids,
                pre_events=tuple(pre_events),
            )

    def _prepare_model_step_in_transaction(
        self,
        run_id: str,
        *,
        step_ordinal: int,
        memory_context: FrozenMemoryContext,
        semantic_compaction: bool,
        compaction_summary: str | None,
        compaction_omitted_item_ids: Sequence[str] | None,
        pre_events: tuple[JournalEvent, ...] = (),
    ) -> PreparedModelStep:
        run = self.get_run(run_id)
        frame = get_run_config(self._connection, run_id)
        snapshot = get_context_revision(self._connection, run_id)
        if snapshot is None:
            snapshot, records = select_context_revision(
                self._connection,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run_id,
                config=frame,
                memory_context=memory_context,
            )
        else:
            if FrozenMemoryContext.from_revision(snapshot) != memory_context:
                raise RuntimeError("model Step changes the frozen Memory context")
            records = load_context_for_revision(
                self._connection,
                run_id=run_id,
                snapshot=snapshot,
            )
        maximum_tokens = frame.maximum_input_tokens
        current_total = snapshot.budget.total_tokens + sum(
            record.estimated_tokens
            for record in records
            if record.item_id not in {reference.item_id for reference in snapshot.history_items}
        )
        # Compact at the model's 90% threshold, then retain no more than the
        # Codex-style 64K token tail when the window is large enough.
        proactive = (
            maximum_tokens is not None
            and step_ordinal > 1
            and current_total >= min(frame.auto_compact_token_limit, maximum_tokens)
        )
        summary = snapshot.compaction_summary if compaction_summary is None else compaction_summary
        current_user_tokens = sum(
            record.estimated_tokens
            for record in records
            if record.run_id == run_id and record.item_id == frame.user_item_id
        )
        compaction_floor = (
            snapshot.budget.total_tokens
            - snapshot.budget.history_tokens
            - snapshot.budget.current_run_tokens
            - len(snapshot.compaction_summary) * 4
            + len(summary) * 4
            + current_user_tokens
        )
        try:
            if proactive:
                source_records = tuple(records)
                source_summary = snapshot.compaction_summary
                compacted = self._compact_revision_in_transaction(
                    run_id,
                    frame=frame,
                    snapshot=snapshot,
                    records=records,
                    target_tokens=max(
                        frame.reserved_current_run_tokens + 1,
                        min(maximum_tokens // 2, _RETAINED_CONTEXT_TOKEN_BUDGET),
                        compaction_floor,
                    ),
                    compaction_summary=compaction_summary,
                    allowed_omitted_item_ids=compaction_omitted_item_ids,
                    semantic_compaction=semantic_compaction,
                    allow_oversized_current_omission=semantic_compaction
                    or compaction_summary is not None,
                )
                if compacted is not None:
                    snapshot, records, compacted_event = compacted
                    if semantic_compaction and compaction_summary is None:
                        raise ContextCompactionRequired(
                            records=source_records,
                            omitted_records=tuple(
                                record
                                for record in source_records
                                if record.item_id not in {item.item_id for item in compacted[1]}
                            ),
                            existing_summary=source_summary,
                        )
                    pre_events = (*pre_events, compacted_event)
            step_input = build_step_input(
                step_ordinal,
                records,
                snapshot,
                current_run_id=run_id,
                config=frame,
            )
        except ContextBudgetExceededError:
            # Deterministically evict the oldest complete historical Turns and
            # append a new revision. The original revision and Journal remain
            # intact so a later semantic summarizer can recover the omitted
            # source without replaying tools.
            source_records = tuple(records)
            source_summary = snapshot.compaction_summary
            compacted = self._compact_revision_in_transaction(
                run_id,
                frame=frame,
                snapshot=snapshot,
                records=records,
                target_tokens=frame.maximum_input_tokens,
                compaction_summary=compaction_summary,
                allowed_omitted_item_ids=compaction_omitted_item_ids,
                semantic_compaction=semantic_compaction,
                allow_oversized_current_omission=semantic_compaction
                or compaction_summary is not None,
            )
            if compacted is None:
                raise
            snapshot, records, compacted_event = compacted
            if semantic_compaction and compaction_summary is None:
                raise ContextCompactionRequired(
                    records=source_records,
                    omitted_records=tuple(
                        record
                        for record in source_records
                        if record.item_id not in {item.item_id for item in compacted[1]}
                    ),
                    existing_summary=source_summary,
                ) from None
            # The compaction event is appended in the same transaction as the
            # revision. Return it as a pre-event so the AgentLoop publishes it
            # before the subsequent model.input_prepared event. EventHub relies
            # on contiguous sequence delivery.
            pre_events = (*pre_events, compacted_event)
            step_input = build_step_input(
                step_ordinal,
                records,
                snapshot,
                current_run_id=run_id,
                config=frame,
            )
        timestamp = utc_now()
        status = self._connection.execute(
            "SELECT status FROM runs WHERE id = ?",
            (run_id,),
        ).fetchone()
        if status is None or status["status"] != "running":
            raise RuntimeError("model input preparation requires a running Run")
        if (
            self._connection.execute(
                "SELECT 1 FROM model_calls WHERE run_id = ? AND outcome IS NULL",
                (run_id,),
            ).fetchone()
            is not None
        ):
            raise RuntimeError("Run already has an unfinished model Step")
        expected_ordinal = int(
            self._connection.execute(
                """
                SELECT COALESCE(MAX(step_ordinal), 0) + 1
                FROM model_calls WHERE run_id = ? AND purpose = 'execution'
                """,
                (run_id,),
            ).fetchone()[0]
        )
        if step_ordinal != expected_ordinal:
            raise RuntimeError("model Step ordinal is not contiguous")
        stored_snapshot = get_context_revision(self._connection, run_id)
        if stored_snapshot is None:
            self._connection.execute(
                "INSERT INTO context_revisions(run_id, revision, record_json) VALUES (?, ?, ?)",
                (run_id, snapshot.revision, canonical_json(snapshot.to_wire())),
            )
        elif stored_snapshot != snapshot:
            raise RuntimeError("model Step changes the frozen Context Revision")
        self._connection.execute(
            """
            INSERT INTO model_calls(
                run_id, call_ordinal, step_ordinal, input_json, prepared_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                run_id,
                self._next_model_call_ordinal(run_id),
                step_ordinal,
                canonical_json(step_input.to_wire()),
                timestamp,
            ),
        )
        event = self._append_event(
            event_type="model.input_prepared",
            thread_id=run.thread_id,
            branch_id=run.branch_id,
            turn_id=run.turn_id,
            run_id=run.id,
            timestamp=timestamp,
            payload={
                "stepOrdinal": step_ordinal,
                "preparedAt": timestamp,
                "contextRevision": snapshot.to_wire() if stored_snapshot is None else None,
                "stepInput": step_input.to_wire(),
            },
        )
        return PreparedModelStep(
            context_revision=snapshot,
            step_input=step_input,
            items=tuple(record.to_context_item() for record in records),
            event=event,
            pre_events=tuple(pre_events),
        )

    def _next_model_call_ordinal(self, run_id: str) -> int:
        return int(
            self._connection.execute(
                "SELECT COALESCE(MAX(call_ordinal), 0) + 1 FROM model_calls WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
        )

    def begin_auxiliary_model_call(
        self, run_id: str, *, purpose: str, input_json: str
    ) -> JournalEvent:
        if purpose not in {"compression", "completion_check"}:
            raise ValueError("auxiliary model call purpose is invalid")
        run = self.get_run(run_id)
        timestamp = utc_now()
        with self._connection:
            call_ordinal = self._next_model_call_ordinal(run_id)
            self._connection.execute(
                """
                INSERT INTO model_calls(
                    run_id, call_ordinal, step_ordinal, input_json, prepared_at, purpose
                ) VALUES (?, ?, NULL, ?, ?, ?)
                """,
                (run_id, call_ordinal, input_json, timestamp, purpose),
            )
            return self._append_event(
                event_type="model.input_prepared",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                timestamp=timestamp,
                payload={
                    "purpose": purpose,
                    "callOrdinal": call_ordinal,
                    "preparedAt": timestamp,
                    "input": json_loads(input_json),
                    "turnId": run.turn_id,
                    "runId": run.id,
                },
            )

    def finish_auxiliary_model_call(
        self,
        run_id: str,
        *,
        call_ordinal: int,
        outcome: str,
        reason_code: str | None,
        usage: ModelUsage | None,
        response_model_id: str | None,
        request_id: str | None,
    ) -> JournalEvent:
        if outcome not in {"completed", "failed", "cancelled"}:
            raise ValueError("auxiliary model call outcome is invalid")
        if outcome == "completed" and reason_code is not None:
            raise ValueError("completed auxiliary model call cannot have a reason")
        if outcome != "completed" and not reason_code:
            raise ValueError("failed auxiliary model call requires a reason")
        _validate_model_step_metadata(
            1, usage=usage, response_model_id=response_model_id, request_id=request_id
        )
        timestamp = utc_now()
        activity_date = local_activity_date(timestamp) if usage is not None else None
        usage_payload = _model_usage_payload(usage) if usage is not None else None
        run = self.get_run(run_id)
        with self._connection:
            updated = self._connection.execute(
                """
                UPDATE model_calls
                SET outcome = ?, reason_code = ?, response_model_id = ?, request_id = ?,
                    usage_json = ?, activity_date = ?, finished_at = ?
                WHERE run_id = ? AND call_ordinal = ?
                  AND purpose IN ('compression', 'completion_check') AND outcome IS NULL
                """,
                (
                    outcome,
                    reason_code,
                    response_model_id,
                    request_id,
                    canonical_json(usage_payload) if usage_payload is not None else None,
                    activity_date,
                    timestamp,
                    run_id,
                    call_ordinal,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError("auxiliary model call is not open")
            if usage is not None:
                self._connection.execute(
                    """
                    INSERT INTO model_usages(
                        thread_id, turn_id, run_id, call_ordinal, step_ordinal,
                        provider_id, model_id, input_tokens, cached_input_tokens,
                        output_tokens, reasoning_output_tokens, total_tokens,
                        activity_date, completed_at
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run.thread_id,
                        run.turn_id,
                        run.id,
                        call_ordinal,
                        run.provider_id,
                        run.model_id,
                        usage.input_tokens,
                        usage.cached_input_tokens,
                        usage.output_tokens,
                        usage.reasoning_output_tokens,
                        usage.total_tokens,
                        activity_date,
                        timestamp,
                    ),
                )
            return self._append_event(
                event_type="model.response_finished",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                timestamp=timestamp,
                payload={
                    "purpose": str(
                        self._connection.execute(
                            "SELECT purpose FROM model_calls WHERE run_id = ? AND call_ordinal = ?",
                            (run_id, call_ordinal),
                        ).fetchone()[0]
                    ),
                    "callOrdinal": call_ordinal,
                    "providerId": run.provider_id,
                    "modelId": run.model_id,
                    "outcome": outcome,
                    "reasonCode": reason_code,
                    "responseModelId": response_model_id,
                    "requestId": request_id,
                    "usage": usage_payload,
                    "activityDate": activity_date,
                    "finishedAt": timestamp,
                    "turnId": run.turn_id,
                    "runId": run.id,
                },
            )

    def _compact_revision_in_transaction(
        self,
        run_id: str,
        *,
        frame: RunConfig,
        snapshot: ContextRevision,
        records: Sequence[ContextItemRecord],
        target_tokens: int | None = None,
        compaction_summary: str | None = None,
        allowed_omitted_item_ids: Sequence[str] | None = None,
        semantic_compaction: bool = False,
        allow_oversized_current_omission: bool = False,
    ) -> tuple[ContextRevision, tuple[ContextItemRecord, ...], JournalEvent] | None:
        current_baseline = tuple(
            record
            for record in records
            if record.run_id == run_id
            and any(item.item_id == record.item_id for item in snapshot.history_items)
        )
        if not current_baseline:
            current_baseline = tuple(
                record
                for record in records
                if record.run_id == run_id and record.item_id == frame.user_item_id
            )
        current_all = tuple(record for record in records if record.run_id == run_id)
        historical = [record for record in records if record.run_id != run_id]
        groups: list[list[ContextItemRecord]] = []
        for record in historical:
            if groups and groups[-1][0].turn_id == record.turn_id:
                groups[-1].append(record)
            else:
                groups.append([record])
        dropped: list[str] = []

        def build_revision(
            records_to_freeze: Sequence[ContextItemRecord],
            history_status: FrozenHistoryStatus,
            summary: str,
            current_run_omitted_through_item_id: str,
        ) -> ContextRevision:
            try:
                return build_context_revision(
                    records_to_freeze,
                    current_run_id=run_id,
                    config=frame,
                    maximum_tokens=frame.maximum_input_tokens,
                    reserved_current_run_tokens=frame.reserved_current_run_tokens,
                    omissions=omissions,
                    memory_context=FrozenMemoryContext.from_revision(snapshot),
                    history_status=history_status,
                    compaction_summary=summary,
                    current_run_omitted_through_item_id=current_run_omitted_through_item_id,
                )
            except ValueError:
                if (
                    not summary
                    or compaction_summary is not None
                    or summary == snapshot.compaction_summary
                ):
                    raise
                # The deterministic fallback summary is optional metadata. It
                # must never make an otherwise usable revision fail its
                # current Run capacity check. A caller-supplied semantic
                # summary is handled above and is never silently discarded.
                return build_context_revision(
                    records_to_freeze,
                    current_run_id=run_id,
                    config=frame,
                    maximum_tokens=frame.maximum_input_tokens,
                    reserved_current_run_tokens=frame.reserved_current_run_tokens,
                    omissions=omissions,
                    memory_context=FrozenMemoryContext.from_revision(snapshot),
                    history_status=history_status,
                    current_run_omitted_through_item_id=current_run_omitted_through_item_id,
                )

        while True:
            retained_history = tuple(item for group in groups for item in group)
            candidate_baseline = retained_history + current_baseline
            current_run_omitted_through_item_id = snapshot.current_run_omitted_through_item_id
            try:
                omissions = (
                    *(
                        (
                            OmissionRecord(
                                source_type="history",
                                source_id=dropped[-1],
                                reason="omitted_by_budget",
                            ),
                        )
                        if dropped
                        else tuple(
                            omission
                            for omission in snapshot.omissions
                            if omission.source_type == "history"
                        )
                    ),
                )
                # A history status entry is only valid while its Run remains in
                # the frozen history. Once the corresponding Turn is evicted,
                # drop that status record as well; retaining an ``included``
                # status would make the new revision fail validation because
                # there is no selected Run to which it can refer.
                retained_history_status = FrozenHistoryStatus(
                    tuple(
                        status
                        for status in snapshot.history_status.runs
                        if status.turn_id not in dropped
                    )
                )
                revision = build_revision(
                    candidate_baseline,
                    retained_history_status,
                    (
                        compaction_summary
                        if compaction_summary is not None
                        else _summarize_context_records(
                            tuple(record for record in records if record.turn_id in dropped)
                        )
                        if dropped
                        else snapshot.compaction_summary
                    ),
                    snapshot.current_run_omitted_through_item_id,
                )
                limit = frame.maximum_input_tokens if target_tokens is None else target_tokens
                current_extra_tokens = sum(
                    item.estimated_tokens
                    for item in current_all
                    if item.item_id not in {ref.item_id for ref in revision.history_items}
                )
                candidate_full = retained_history + current_all
                step_tokens = revision.budget.total_tokens + current_extra_tokens
                if step_tokens > limit:
                    from ..agent.compaction import trim_context_records

                    fixed_without_current = (
                        revision.budget.total_tokens - revision.budget.current_run_tokens
                    )
                    current_capacity = (
                        limit
                        - fixed_without_current
                        - revision.budget.reserved_current_run_tokens
                    )
                    if current_capacity >= 1:
                        trimmed = trim_context_records(
                            current_all,
                            maximum_tokens=current_capacity,
                            preserve_recent_user_tokens=20_000,
                            retain_latest_oversized=not allow_oversized_current_omission,
                        )
                        if not (
                            trimmed.truncated and trimmed.retained_tokens <= current_capacity
                        ):
                            # Codex-style mid-turn fallback: the protected suffix
                            # itself may be larger than the remaining window.
                            # Drop suffix protection and keep only what fits; the
                            # omitted records feed the deterministic summary below
                            # and remain recoverable through history_read.
                            trimmed = trim_context_records(
                                current_all,
                                maximum_tokens=current_capacity,
                                preserve_suffix_units=0,
                                preserve_recent_user_tokens=20_000,
                                retain_latest_oversized=False,
                            )
                        if trimmed.truncated and trimmed.retained_tokens <= current_capacity:
                            omitted_current_ids = set(trimmed.omitted_item_ids)
                            current_run_omitted_through_item_id = current_all[-1].item_id
                            selected_current = tuple(
                                item
                                for item in current_all
                                if item.item_id not in omitted_current_ids
                            )
                            candidate_baseline = retained_history + selected_current
                            candidate_full = retained_history + selected_current
                            current_extra_tokens = 0
                            summary_records = tuple(
                                record
                                for record in records
                                if record.turn_id in dropped
                                or record.item_id in omitted_current_ids
                            )
                            if (
                                semantic_compaction
                                and compaction_summary is None
                                and summary_records
                            ):
                                # Codex-style mid-turn checkpoint: summarize the
                                # omitted current-Run units with the model instead
                                # of persisting a lossy deterministic note.
                                raise ContextCompactionRequired(
                                    records=records,
                                    omitted_records=summary_records,
                                    existing_summary=snapshot.compaction_summary,
                                )
                            revision = build_revision(
                                candidate_baseline,
                                retained_history_status,
                                (
                                    compaction_summary
                                    if compaction_summary is not None
                                    else _summarize_context_records(summary_records)
                                    if summary_records
                                    else snapshot.compaction_summary
                                ),
                                current_run_omitted_through_item_id,
                            )
                            step_tokens = revision.budget.total_tokens
                if (
                    step_tokens > limit
                    and revision.compaction_summary
                    and compaction_summary is None
                ):
                    # A summary is useful only when it fits. Preserve the
                    # executable current Run boundary over an oversized note.
                    revision = build_context_revision(
                        candidate_baseline,
                        current_run_id=run_id,
                        config=frame,
                        maximum_tokens=frame.maximum_input_tokens,
                        reserved_current_run_tokens=frame.reserved_current_run_tokens,
                        omissions=omissions,
                        memory_context=FrozenMemoryContext.from_revision(snapshot),
                        history_status=retained_history_status,
                        current_run_omitted_through_item_id=current_run_omitted_through_item_id,
                    )
                    step_tokens = revision.budget.total_tokens + current_extra_tokens
                if step_tokens > limit:
                    raise ValueError("over_budget")
                if not dropped and tuple(item.item_id for item in candidate_full) == tuple(
                    item.item_id for item in records
                ):
                    # A threshold check is allowed to find that no complete
                    # unit can be removed. Do not create a new revision that
                    # merely repeats the current input.
                    return None
                if allowed_omitted_item_ids is not None:
                    omitted_item_id_set = {item.item_id for item in records} - {
                        item.item_id for item in candidate_full
                    }
                    if not omitted_item_id_set.issubset(set(allowed_omitted_item_ids)):
                        # The summary was generated from a narrower source
                        # than this candidate. Never persist a revision that
                        # would omit facts the summary could not have seen.
                        return None
                omitted_item_ids = [
                    item.item_id
                    for item in records
                    if item.item_id not in {candidate.item_id for candidate in candidate_full}
                ]
                revision = replace(revision, revision=snapshot.revision + 1)
                self._connection.execute(
                    "INSERT INTO context_revisions(run_id, revision, record_json) VALUES (?, ?, ?)",
                    (run_id, revision.revision, canonical_json(revision.to_wire())),
                )
                run = self.get_run(run_id)
                compacted_event = self._append_event(
                    event_type="context.compacted",
                    thread_id=run.thread_id,
                    branch_id=run.branch_id,
                    turn_id=run.turn_id,
                    run_id=run.id,
                    timestamp=utc_now(),
                    payload={
                        "revision": revision.revision,
                        "droppedTurns": dropped,
                        "omittedItemIds": omitted_item_ids,
                        "trigger": (
                            "threshold"
                            if target_tokens is not None
                            and target_tokens < frame.maximum_input_tokens
                            else "budget_exceeded"
                        ),
                        "targetTokens": limit,
                        "contextRevision": revision.to_wire(),
                    },
                )
                return revision, candidate_full, compacted_event
            except ValueError:
                if not groups:
                    break
                removed = groups.pop(0)
                dropped.append(removed[0].turn_id)
        return None

    def complete_provider_step(
        self,
        run_id: str,
        *,
        step_ordinal: int,
        assistant_item_id: str | None,
        tool_calls: Sequence[ToolCall],
        reasoning_content: str | None,
        usage: ModelUsage | None,
        response_model_id: str | None,
        request_id: str | None,
    ) -> CompletedProviderStep:
        _validate_model_step_metadata(
            step_ordinal,
            usage=usage,
            response_model_id=response_model_id,
            request_id=request_id,
        )
        run = self.get_run(run_id)
        step_id = f"step_{uuid.uuid4().hex}" if tool_calls else None
        events: list[JournalEvent] = []
        item_ids: list[str] = []
        with self._connection:
            self._require_open_model_step(run_id, step_ordinal)
            if assistant_item_id is not None:
                events.append(
                    self._terminalize_assistant_item_in_transaction(
                        assistant_item_id,
                        status="completed",
                        timestamp=utc_now(),
                        step_id=step_id,
                    )
                )
            for index, call in enumerate(tool_calls):
                item_id, event = self._create_tool_call_item_in_transaction(
                    run,
                    step_id=step_id,
                    call=call,
                    reasoning_content=reasoning_content if index == 0 else None,
                    timestamp=utc_now(),
                )
                item_ids.append(item_id)
                events.append(event)
            events.append(
                self._finish_model_step_in_transaction(
                    run,
                    step_ordinal=step_ordinal,
                    outcome="completed",
                    reason_code=None,
                    usage=usage,
                    response_model_id=response_model_id,
                    request_id=request_id,
                    timestamp=utc_now(),
                )
            )
        return CompletedProviderStep(
            step_id=step_id,
            tool_call_item_ids=tuple(item_ids),
            events=tuple(events),
        )

    def fail_provider_step(
        self,
        run_id: str,
        *,
        step_ordinal: int,
        outcome: str,
        reason_code: str,
        assistant_item_id: str | None,
        response_model_id: str | None = None,
        request_id: str | None = None,
    ) -> tuple[JournalEvent, ...]:
        if outcome not in {"failed", "cancelled"}:
            raise ValueError("failed Provider Step outcome is invalid")
        if not reason_code:
            raise ValueError("failed Provider Step reason is required")
        _validate_model_step_metadata(
            step_ordinal,
            usage=None,
            response_model_id=response_model_id,
            request_id=request_id,
        )
        run = self.get_run(run_id)
        events: list[JournalEvent] = []
        timestamp = utc_now()
        with self._connection:
            self._require_open_model_step(run_id, step_ordinal)
            if assistant_item_id is not None:
                events.append(
                    self._terminalize_assistant_item_in_transaction(
                        assistant_item_id,
                        status=outcome,
                        timestamp=timestamp,
                        step_id=None,
                    )
                )
            events.append(
                self._finish_model_step_in_transaction(
                    run,
                    step_ordinal=step_ordinal,
                    outcome=outcome,
                    reason_code=reason_code,
                    usage=None,
                    response_model_id=response_model_id,
                    request_id=request_id,
                    timestamp=timestamp,
                )
            )
        return tuple(events)

    def _require_open_model_step(self, run_id: str, step_ordinal: int) -> None:
        row = self._connection.execute(
            """
            SELECT ms.outcome, r.status
            FROM model_calls ms JOIN runs r ON r.id = ms.run_id
            WHERE ms.run_id = ? AND ms.step_ordinal = ? AND ms.purpose = 'execution'
            """,
            (run_id, step_ordinal),
        ).fetchone()
        if row is None:
            raise RuntimeError("model response has no prepared Step")
        if row["outcome"] is not None:
            raise RuntimeError("model response Step is already finished")
        if row["status"] != "running":
            raise RuntimeError("model response completion requires a running Run")

    def _terminalize_assistant_item_in_transaction(
        self,
        item_id: str,
        *,
        status: str,
        timestamp: str,
        step_id: str | None,
    ) -> JournalEvent:
        row = item_row(self._connection, item_id)
        if row["kind"] != "message" or row["role"] != "assistant" or row["status"] != "streaming":
            raise RuntimeError("assistant item is not streaming")
        data = json_loads(row["data_json"])
        if step_id is not None:
            data["stepId"] = step_id
        updated = self._connection.execute(
            """
            UPDATE items SET status = ?, updated_at = ?, data_json = ?
            WHERE id = ? AND status = 'streaming'
            """,
            (
                status,
                timestamp,
                json_dumps(data, separators=(",", ":"), ensure_ascii=False),
                item_id,
            ),
        )
        if updated.rowcount != 1:
            raise RuntimeError("assistant item is not streaming")
        item = self._item_payload_from_row(
            row,
            status=status,
            updated_at=timestamp,
            data=data,
        )
        return self._append_event(
            event_type="item.completed",
            thread_id=str(row["thread_id"]),
            branch_id=str(row["branch_id"]),
            turn_id=str(row["turn_id"]),
            run_id=str(row["run_id"]),
            item_id=item_id,
            timestamp=timestamp,
            payload={"item": item},
        )

    def _create_tool_call_item_in_transaction(
        self,
        run: RunDescriptor,
        *,
        step_id: str | None,
        call: ToolCall,
        reasoning_content: str | None,
        timestamp: str,
    ) -> tuple[str, JournalEvent]:
        if step_id is None:
            raise RuntimeError("Tool call response has no Step ID")
        item_id = f"item_{uuid.uuid4().hex}"
        ordinal = next_item_ordinal(self._connection, run.id)
        data: dict[str, Any] = {
            "stepId": step_id,
            "callId": call.id,
            "toolName": call.name,
            "arguments": call.arguments,
        }
        if reasoning_content is not None:
            data["reasoningContent"] = reasoning_content
        item = self._item_payload(
            item_id=item_id,
            turn_id=run.turn_id,
            run_id=run.id,
            ordinal=ordinal,
            kind="tool_call",
            role="assistant",
            status="running",
            content="",
            data=data,
            created_at=timestamp,
            updated_at=timestamp,
        )
        self._connection.execute(
            """
            INSERT INTO items(
                id, turn_id, run_id, ordinal, kind, role, status, content,
                created_at, updated_at, data_json
            ) VALUES (?, ?, ?, ?, 'tool_call', 'assistant', 'running', '', ?, ?, ?)
            """,
            (
                item_id,
                run.turn_id,
                run.id,
                ordinal,
                timestamp,
                timestamp,
                json_dumps(data, separators=(",", ":"), ensure_ascii=False),
            ),
        )
        event = self._append_event(
            event_type="item.started",
            thread_id=run.thread_id,
            branch_id=run.branch_id,
            turn_id=run.turn_id,
            run_id=run.id,
            item_id=item_id,
            timestamp=timestamp,
            payload={"item": item},
        )
        return item_id, event

    def _finish_model_step_in_transaction(
        self,
        run: RunDescriptor,
        *,
        step_ordinal: int,
        outcome: str,
        reason_code: str | None,
        usage: ModelUsage | None,
        response_model_id: str | None,
        request_id: str | None,
        timestamp: str,
    ) -> JournalEvent:
        call = self._connection.execute(
            "SELECT call_ordinal FROM model_calls "
            "WHERE run_id = ? AND step_ordinal = ? AND purpose = 'execution'",
            (run.id, step_ordinal),
        ).fetchone()
        if call is None:
            raise RuntimeError("model response Step is not open")
        call_ordinal = int(call["call_ordinal"])
        activity_date = local_activity_date(timestamp) if usage is not None else None
        usage_payload = _model_usage_payload(usage) if usage is not None else None
        updated = self._connection.execute(
            """
            UPDATE model_calls
            SET outcome = ?, reason_code = ?, response_model_id = ?, request_id = ?,
                usage_json = ?, activity_date = ?, finished_at = ?
            WHERE run_id = ? AND call_ordinal = ? AND purpose = 'execution' AND outcome IS NULL
            """,
            (
                outcome,
                reason_code,
                response_model_id,
                request_id,
                canonical_json(usage_payload) if usage_payload is not None else None,
                activity_date,
                timestamp,
                run.id,
                call_ordinal,
            ),
        )
        if updated.rowcount != 1:
            raise RuntimeError("model response Step is not open")
        if usage is not None:
            assert activity_date is not None
            self._connection.execute(
                """
                INSERT INTO model_usages(
                    thread_id, turn_id, run_id, call_ordinal, step_ordinal, provider_id, model_id,
                    input_tokens, cached_input_tokens, output_tokens,
                    reasoning_output_tokens, total_tokens, activity_date, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run.thread_id,
                    run.turn_id,
                    run.id,
                    call_ordinal,
                    step_ordinal,
                    run.provider_id,
                    run.model_id,
                    usage.input_tokens,
                    usage.cached_input_tokens,
                    usage.output_tokens,
                    usage.reasoning_output_tokens,
                    usage.total_tokens,
                    activity_date,
                    timestamp,
                ),
            )
        return self._append_event(
            event_type="model.response_finished",
            thread_id=run.thread_id,
            branch_id=run.branch_id,
            turn_id=run.turn_id,
            run_id=run.id,
            timestamp=timestamp,
            payload={
                "stepOrdinal": step_ordinal,
                "providerId": run.provider_id,
                "modelId": run.model_id,
                "outcome": outcome,
                "reasonCode": reason_code,
                "responseModelId": response_model_id,
                "requestId": request_id,
                "usage": usage_payload,
                "activityDate": activity_date,
                "finishedAt": timestamp,
            },
        )

    def read_usage(self) -> UsageSnapshot:
        return read_usage(self._connection)

    def create_assistant_item(self, run_id: str) -> tuple[str, JournalEvent]:
        run = self.get_run(run_id)
        item_id = f"item_{uuid.uuid4().hex}"
        timestamp = utc_now()
        ordinal = int(
            self._connection.execute(
                "SELECT COALESCE(MAX(ordinal), 0) + 1 FROM items WHERE run_id = ?",
                (run_id,),
            ).fetchone()[0]
        )
        item = self._item_payload(
            item_id=item_id,
            turn_id=run.turn_id,
            run_id=run.id,
            ordinal=ordinal,
            kind="message",
            role="assistant",
            status="streaming",
            content="",
            data={},
            created_at=timestamp,
            updated_at=timestamp,
        )
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO items(
                    id, turn_id, run_id, ordinal, kind, role, status, content,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'message', 'assistant', 'streaming', '', ?, ?)
                """,
                (item_id, run.turn_id, run.id, ordinal, timestamp, timestamp),
            )
            event = self._append_event(
                event_type="item.started",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                item_id=item_id,
                timestamp=timestamp,
                payload={"item": item},
            )
        return item_id, event

    def find_steer_item(self, run_id: str, request_id: str) -> JsonObject | None:
        """Find a previously persisted supplement by its client idempotency key."""

        rows = self._connection.execute(
            """
            SELECT id, turn_id, run_id, ordinal, kind, role, status, content,
                   created_at, updated_at, data_json
            FROM items
            WHERE run_id = ? AND kind = 'message' AND role = 'user'
            ORDER BY ordinal ASC
            """,
            (run_id,),
        ).fetchall()
        for row in rows:
            data = json_loads(str(row["data_json"]))
            if (
                isinstance(data, dict)
                and data.get("steer") is True
                and data.get("clientRequestId") == request_id
            ):
                return self._item_payload_from_row(row, data=data)
        return None

    def find_steer_item_by_client_request_id(
        self,
        request_id: str,
    ) -> tuple[JsonObject, str] | None:
        rows = self._connection.execute(
            """
            SELECT i.id, i.turn_id, i.run_id, i.ordinal, i.kind, i.role, i.status,
                   i.content, i.created_at, i.updated_at, i.data_json, t.thread_id
            FROM items i JOIN turns t ON t.id = i.turn_id
            WHERE i.kind = 'message' AND i.role = 'user'
              AND json_extract(i.data_json, '$.steer') = 1
              AND json_extract(i.data_json, '$.clientRequestId') = ?
            ORDER BY i.created_at DESC, i.id DESC
            LIMIT 1
            """,
            (request_id,),
        ).fetchall()
        if not rows:
            return None
        row = rows[0]
        data = json_loads(str(row["data_json"]))
        if not isinstance(data, dict):
            raise RuntimeError("steer Item data is invalid")
        return self._item_payload_from_row(row, data=data), str(row["thread_id"])

    def append_steer_item_idempotent(
        self,
        run_id: str,
        content: str,
        request_id: str,
        attachments: Sequence[AttachmentRef] = (),
    ) -> tuple[JournalEvent, bool]:
        """Persist an in-flight user supplement; consumed by the next model step."""

        timestamp = utc_now()
        with self._connection:
            run = self.get_run(run_id)
            status = self._connection.execute(
                "SELECT status FROM runs WHERE id = ?", (run_id,)
            ).fetchone()
            if status is None or status["status"] not in {"queued", "running"}:
                raise LookupError("run is no longer active")
            existing = self.find_steer_item(run_id, request_id)
            if existing is not None:
                if existing["content"] != content or (
                    message_attachment_refs(existing.get("data", {})) != tuple(attachments)
                ):
                    raise LookupError(
                        "clientRequestId was already used with different steer content"
                    )
                prior = self._connection.execute(
                    """SELECT * FROM events
                       WHERE run_id = ? AND item_id = ? AND event_type = 'run.steered'
                       ORDER BY seq DESC LIMIT 1""",
                    (run_id, existing["id"]),
                ).fetchone()
                if prior is None:
                    raise RuntimeError("persisted steer item is missing its journal event")
                return event_from_row(prior), False
            item_id = f"item_{uuid.uuid4().hex}"
            ordinal = next_item_ordinal(self._connection, run_id)
            data: JsonObject = {
                "steer": True,
                "clientRequestId": request_id,
                "status": "received",
            }
            if attachments:
                data["attachments"] = attachment_refs_to_wire(attachments)
            item = self._item_payload(
                item_id=item_id,
                turn_id=run.turn_id,
                run_id=run_id,
                ordinal=ordinal,
                kind="message",
                role="user",
                status="streaming",
                content=content,
                data=data,
                created_at=timestamp,
                updated_at=timestamp,
            )
            self._connection.execute(
                """
                INSERT INTO items(
                    id, turn_id, run_id, ordinal, kind, role, status, content,
                    created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, 'message', 'user', 'streaming', ?, ?, ?, ?)
                """,
                (
                    item_id,
                    run.turn_id,
                    run_id,
                    ordinal,
                    content,
                    timestamp,
                    timestamp,
                    json_dumps(data, separators=(",", ":"), ensure_ascii=False),
                ),
            )
            return self._append_event(
                event_type="run.steered",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run_id,
                item_id=item_id,
                timestamp=timestamp,
                payload={
                    "content": content,
                    "clientRequestId": request_id,
                    "status": "received",
                    "item": item,
                },
            ), True

    def _mark_received_steers_processed_in_transaction(
        self, run_id: str, step_ordinal: int
    ) -> tuple[JournalEvent, ...]:
        run = self.get_run(run_id)
        events: list[JournalEvent] = []
        rows = self._connection.execute(
            """SELECT id, turn_id, run_id, ordinal, kind, role, status, content,
                      created_at, updated_at, data_json
               FROM items WHERE run_id = ? AND kind = 'message' AND role = 'user'
                 AND status = 'streaming' ORDER BY ordinal ASC""",
            (run_id,),
        ).fetchall()
        for row in rows:
            data = json_loads(str(row["data_json"]))
            if (
                not isinstance(data, dict)
                or data.get("steer") is not True
                or data.get("status") != "received"
            ):
                continue
            timestamp = utc_now()
            data.update(status="processed", stepOrdinal=step_ordinal)
            self._connection.execute(
                "UPDATE items SET status = 'completed', updated_at = ?, data_json = ? WHERE id = ?",
                (timestamp, json_dumps(data, separators=(",", ":"), ensure_ascii=False), row["id"]),
            )
            item = self._item_payload_from_row(
                row, status="completed", data=data, updated_at=timestamp
            )
            events.append(
                self._append_event(
                    event_type="item.completed",
                    thread_id=run.thread_id,
                    branch_id=run.branch_id,
                    turn_id=run.turn_id,
                    run_id=run_id,
                    item_id=str(row["id"]),
                    timestamp=timestamp,
                    payload={"item": item},
                )
            )
        return tuple(events)

    def append_text_delta(self, item_id: str, delta: str) -> JournalEvent:
        location = item_location(self._connection, item_id)
        timestamp = utc_now()
        with self._connection:
            updated = self._connection.execute(
                """
                UPDATE items SET content = content || ?, updated_at = ?
                WHERE id = ? AND status = 'streaming'
                """,
                (delta, timestamp, item_id),
            )
            if updated.rowcount != 1:
                raise RuntimeError("assistant item is not streaming")
            return self._append_event(
                event_type="item.delta",
                thread_id=location["thread_id"],
                branch_id=location["branch_id"],
                turn_id=location["turn_id"],
                run_id=location["run_id"],
                item_id=item_id,
                timestamp=timestamp,
                payload={"delta": delta},
            )

    def complete_assistant_item(
        self,
        item_id: str,
        *,
        step_id: str | None = None,
    ) -> JournalEvent:
        """Complete streamed assistant text before a tool round continues.

        A provider may return both assistant narration and tool calls in one
        response.  The shared ``stepId`` lets provider-context reconstruction
        fold those separately projected Items back into the original assistant
        message without coupling the UI projection to provider wire formats.
        """

        row = item_row(self._connection, item_id)
        if row["kind"] != "message" or row["role"] != "assistant":
            raise RuntimeError("item is not an assistant message")
        if row["status"] != "streaming":
            raise RuntimeError("assistant item is not streaming")
        data = json_loads(row["data_json"])
        if step_id is not None:
            data["stepId"] = step_id
        timestamp = utc_now()
        with self._connection:
            updated = self._connection.execute(
                """
                UPDATE items SET status = 'completed', updated_at = ?, data_json = ?
                WHERE id = ? AND status = 'streaming'
                """,
                (
                    timestamp,
                    json_dumps(data, separators=(",", ":"), ensure_ascii=False),
                    item_id,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError("assistant item is not streaming")
            location = item_location(self._connection, item_id)
            item = self._item_payload_from_row(
                row,
                status="completed",
                updated_at=timestamp,
                data=data,
            )
            return self._append_event(
                event_type="item.completed",
                thread_id=location["thread_id"],
                branch_id=location["branch_id"],
                turn_id=location["turn_id"],
                run_id=location["run_id"],
                item_id=item_id,
                timestamp=timestamp,
                payload={"item": item},
            )

    def create_tool_call_item(
        self,
        run_id: str,
        *,
        step_id: str,
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        reasoning_content: str | None = None,
    ) -> tuple[str, JournalEvent]:
        run = self.get_run(run_id)
        item_id = f"item_{uuid.uuid4().hex}"
        timestamp = utc_now()
        ordinal = next_item_ordinal(self._connection, run_id)
        data = {
            "stepId": step_id,
            "callId": call_id,
            "toolName": tool_name,
            "arguments": arguments,
        }
        if reasoning_content is not None:
            data["reasoningContent"] = reasoning_content
        item = self._item_payload(
            item_id=item_id,
            turn_id=run.turn_id,
            run_id=run.id,
            ordinal=ordinal,
            kind="tool_call",
            role="assistant",
            status="running",
            content="",
            data=data,
            created_at=timestamp,
            updated_at=timestamp,
        )
        with self._connection:
            self._connection.execute(
                """
                INSERT INTO items(
                    id, turn_id, run_id, ordinal, kind, role, status, content,
                    created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, 'tool_call', 'assistant', 'running', '', ?, ?, ?)
                """,
                (
                    item_id,
                    run.turn_id,
                    run.id,
                    ordinal,
                    timestamp,
                    timestamp,
                    json_dumps(
                        data,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ),
                ),
            )
            event = self._append_event(
                event_type="item.started",
                thread_id=run.thread_id,
                branch_id=run.branch_id,
                turn_id=run.turn_id,
                run_id=run.id,
                item_id=item_id,
                timestamp=timestamp,
                payload={"item": item},
            )
        return item_id, event

    def complete_tool_call(
        self,
        tool_call_item_id: str,
        *,
        status: str,
        result: dict[str, Any],
        result_content: str,
        file_change: FileChangeCapture | None = None,
    ) -> tuple[JournalEvent, ...]:
        if status not in {"completed", "failed", "cancelled"}:
            raise ValueError("tool status is not terminal")
        row = item_row(self._connection, tool_call_item_id)
        if row["kind"] != "tool_call" or row["status"] != "running":
            raise RuntimeError("tool call item is not running")
        timestamp = utc_now()
        call_data = json_loads(row["data_json"])
        if file_change is not None and file_change.operation != call_data["toolName"]:
            raise ValueError("file change operation does not match its Tool Call")
        call_data["outcome"] = status
        duration_ms = result.get("durationMs")
        if isinstance(duration_ms, int) and not isinstance(duration_ms, bool):
            call_data["durationMs"] = duration_ms
        result_item_id = f"item_{uuid.uuid4().hex}"
        result_ordinal = next_item_ordinal(self._connection, str(row["run_id"]))
        result_data = {
            "stepId": call_data["stepId"],
            "callId": call_data["callId"],
            "toolCallItemId": tool_call_item_id,
            "toolName": call_data["toolName"],
            "result": result,
        }
        call_item = self._item_payload_from_row(
            row,
            status=status,
            updated_at=timestamp,
            data=call_data,
        )
        result_item = self._item_payload(
            item_id=result_item_id,
            turn_id=str(row["turn_id"]),
            run_id=str(row["run_id"]),
            ordinal=result_ordinal,
            kind="tool_result",
            role="tool",
            status=status,
            content=result_content,
            data=result_data,
            created_at=timestamp,
            updated_at=timestamp,
        )
        with self._connection:
            updated = self._connection.execute(
                """
                UPDATE items SET status = ?, updated_at = ?, data_json = ?
                WHERE id = ? AND status = 'running'
                """,
                (
                    status,
                    timestamp,
                    json_dumps(
                        call_data,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ),
                    tool_call_item_id,
                ),
            )
            if updated.rowcount != 1:
                raise RuntimeError("tool call item is not running")
            self._connection.execute(
                """
                INSERT INTO items(
                    id, turn_id, run_id, ordinal, kind, role, status, content,
                    created_at, updated_at, data_json
                ) VALUES (?, ?, ?, ?, 'tool_result', 'tool', ?, ?, ?, ?, ?)
                """,
                (
                    result_item_id,
                    row["turn_id"],
                    row["run_id"],
                    result_ordinal,
                    status,
                    result_content,
                    timestamp,
                    timestamp,
                    json_dumps(
                        result_data,
                        separators=(",", ":"),
                        ensure_ascii=False,
                    ),
                ),
            )
            call_event = self._append_event(
                event_type="item.completed",
                thread_id=row["thread_id"],
                branch_id=row["branch_id"],
                turn_id=row["turn_id"],
                run_id=row["run_id"],
                item_id=tool_call_item_id,
                timestamp=timestamp,
                payload={"item": call_item},
            )
            result_event = self._append_event(
                event_type="item.completed",
                thread_id=row["thread_id"],
                branch_id=row["branch_id"],
                turn_id=row["turn_id"],
                run_id=row["run_id"],
                item_id=result_item_id,
                timestamp=timestamp,
                payload={"item": result_item},
            )
            events = [call_event, result_event]
            if file_change is not None:
                record = file_change.to_record(
                    thread_id=str(row["thread_id"]),
                    tool_call_item_id=tool_call_item_id,
                    recorded_at=timestamp,
                )
                # Include the actual event envelope and scoped payload fields in
                # this byte cap; an oversized patch is never partially persisted.
                predicted = JournalEvent(
                    seq=result_event.seq + 1,
                    schema_version=result_event.schema_version,
                    type="file.change_recorded",
                    thread_id=str(row["thread_id"]),
                    branch_id=str(row["branch_id"]),
                    turn_id=str(row["turn_id"]),
                    run_id=str(row["run_id"]),
                    item_id=tool_call_item_id,
                    timestamp=timestamp,
                    payload={
                        **record,
                        "turnId": row["turn_id"],
                        "runId": row["run_id"],
                        "itemId": tool_call_item_id,
                    },
                )
                if (
                    len(canonical_json(predicted.to_wire()).encode("utf-8"))
                    > MAX_CHANGE_EVENT_BYTES
                ):
                    record = FileChangeCapture(
                        file_change.path,
                        file_change.operation,
                        file_change.before,
                        file_change.after,
                        reason="too_large",
                    ).to_record(
                        thread_id=str(row["thread_id"]),
                        tool_call_item_id=tool_call_item_id,
                        recorded_at=timestamp,
                    )
                event = self._append_event(
                    event_type="file.change_recorded",
                    thread_id=row["thread_id"],
                    branch_id=row["branch_id"],
                    turn_id=row["turn_id"],
                    run_id=row["run_id"],
                    item_id=tool_call_item_id,
                    timestamp=timestamp,
                    payload=record,
                )
                self._connection.execute(
                    "INSERT INTO file_changes(tool_call_item_id, record_json) VALUES (?, ?)",
                    (tool_call_item_id, canonical_json(record)),
                )
                events.append(event)
        return tuple(events)

    def terminalize_run(
        self,
        run_id: str,
        status: str,
        *,
        reason_code: str | None = None,
        _finish_open_model_step: bool = False,
    ) -> tuple[JournalEvent, ...]:
        if status not in _TERMINAL_RUN_STATUSES:
            raise ValueError("run status is not terminal")
        run = self.get_run(run_id)
        timestamp = utc_now()
        with self._connection:
            row = self._connection.execute(
                "SELECT status FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if row["status"] in _TERMINAL_RUN_STATUSES:
                return ()
            open_steps = self._connection.execute(
                """
                SELECT call_ordinal, step_ordinal, purpose FROM model_calls
                WHERE run_id = ? AND outcome IS NULL
                ORDER BY step_ordinal
                """,
                (run_id,),
            ).fetchall()
            if len(open_steps) > 1:
                raise RuntimeError("Run has multiple unfinished model Steps")
            if open_steps and not _finish_open_model_step:
                raise RuntimeError("Run cannot settle with an unfinished model Step")
            if _finish_open_model_step and (
                status not in {"failed", "cancelled"} or reason_code is None
            ):
                raise RuntimeError("model Step recovery requires a failed Run reason")
            active_items = self._connection.execute(
                """
                SELECT id, ordinal, kind, role, status, content, created_at, data_json
                FROM items
                WHERE run_id = ? AND status IN ('streaming', 'running')
                ORDER BY ordinal
                """,
                (run_id,),
            ).fetchall()
            if status == "completed" and any(
                item_row["kind"] == "tool_call" for item_row in active_items
            ):
                raise RuntimeError("run cannot complete with an active tool call")
            events: list[JournalEvent] = []
            for item_row in active_items:
                item_id = str(item_row["id"])
                item_data = json_loads(item_row["data_json"])
                if item_row["kind"] == "tool_call":
                    item_data["outcome"] = status
                elif item_data.get("steer") is True and item_data.get("status") == "received":
                    item_data["status"] = "unprocessed"
                self._connection.execute(
                    "UPDATE items SET status = ?, updated_at = ?, data_json = ? WHERE id = ?",
                    (
                        status,
                        timestamp,
                        json_dumps(
                            item_data,
                            separators=(",", ":"),
                            ensure_ascii=False,
                        ),
                        item_id,
                    ),
                )
                item = self._item_payload(
                    item_id=item_id,
                    turn_id=run.turn_id,
                    run_id=run.id,
                    ordinal=int(item_row["ordinal"]),
                    kind=str(item_row["kind"]),
                    role=(str(item_row["role"]) if item_row["role"] is not None else None),
                    status=status,
                    content=str(item_row["content"]),
                    data=item_data,
                    created_at=str(item_row["created_at"]),
                    updated_at=timestamp,
                )
                events.append(
                    self._append_event(
                        event_type="item.completed",
                        thread_id=run.thread_id,
                        branch_id=run.branch_id,
                        turn_id=run.turn_id,
                        run_id=run.id,
                        item_id=item_id,
                        timestamp=timestamp,
                        payload={"item": item},
                    )
                )
                if item_row["kind"] == "tool_call":
                    result_item_id = f"item_{uuid.uuid4().hex}"
                    result_ordinal = next_item_ordinal(self._connection, run_id)
                    error_code = reason_code or (
                        "cancelled" if status == "cancelled" else "run_failed"
                    )
                    result = {
                        "toolCallId": item_data["callId"],
                        "toolName": item_data["toolName"],
                        "ok": False,
                        "output": "",
                        "cancelled": status == "cancelled",
                        # A terminalized call has no tool-specific execution
                        # details: it may never have started, or its result
                        # may have been lost during interruption. Keep the
                        # synthetic result within the canonical detail schema
                        # shared by every provider tool instead of inventing
                        # process/file fields that do not belong to this tool.
                        "truncated": False,
                        "errorCode": error_code,
                    }
                    result_content = json_dumps(
                        result,
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    result_data = {
                        "stepId": item_data["stepId"],
                        "callId": item_data["callId"],
                        "toolCallItemId": item_id,
                        "toolName": item_data["toolName"],
                        "result": result,
                    }
                    result_item = self._item_payload(
                        item_id=result_item_id,
                        turn_id=run.turn_id,
                        run_id=run.id,
                        ordinal=result_ordinal,
                        kind="tool_result",
                        role="tool",
                        status=status,
                        content=result_content,
                        data=result_data,
                        created_at=timestamp,
                        updated_at=timestamp,
                    )
                    self._connection.execute(
                        """
                        INSERT INTO items(
                            id, turn_id, run_id, ordinal, kind, role, status, content,
                            created_at, updated_at, data_json
                        ) VALUES (?, ?, ?, ?, 'tool_result', 'tool', ?, ?, ?, ?, ?)
                        """,
                        (
                            result_item_id,
                            run.turn_id,
                            run.id,
                            result_ordinal,
                            status,
                            result_content,
                            timestamp,
                            timestamp,
                            json_dumps(
                                result_data,
                                separators=(",", ":"),
                                ensure_ascii=False,
                            ),
                        ),
                    )
                    events.append(
                        self._append_event(
                            event_type="item.completed",
                            thread_id=run.thread_id,
                            branch_id=run.branch_id,
                            turn_id=run.turn_id,
                            run_id=run.id,
                            item_id=result_item_id,
                            timestamp=timestamp,
                            payload={"item": result_item},
                        )
                    )
            if open_steps:
                open_call = open_steps[0]
                if open_call["purpose"] == "execution":
                    events.append(
                        self._finish_model_step_in_transaction(
                            run,
                            step_ordinal=int(open_call["step_ordinal"]),
                            outcome=status,
                            reason_code=reason_code,
                            usage=None,
                            response_model_id=None,
                            request_id=None,
                            timestamp=timestamp,
                        )
                    )
                else:
                    updated = self._connection.execute(
                        """UPDATE model_calls SET outcome = ?, reason_code = ?, finished_at = ?
                           WHERE run_id = ? AND call_ordinal = ? AND outcome IS NULL""",
                        (status, reason_code, timestamp, run_id, open_call["call_ordinal"]),
                    )
                    if updated.rowcount != 1:
                        raise RuntimeError("auxiliary model call recovery failed")
                    events.append(
                        self._append_event(
                            event_type="model.response_finished",
                            thread_id=run.thread_id,
                            branch_id=run.branch_id,
                            turn_id=run.turn_id,
                            run_id=run.id,
                            timestamp=timestamp,
                            payload={
                                "purpose": open_call["purpose"],
                                "callOrdinal": open_call["call_ordinal"],
                                "providerId": run.provider_id,
                                "modelId": run.model_id,
                                "outcome": status,
                                "reasonCode": reason_code,
                                "responseModelId": None,
                                "requestId": None,
                                "usage": None,
                                "activityDate": None,
                                "finishedAt": timestamp,
                                "turnId": run.turn_id,
                                "runId": run.id,
                            },
                        )
                    )
            self._connection.execute(
                "UPDATE runs SET status = ?, settled_at = ?, reason_code = ? WHERE id = ?",
                (status, timestamp, reason_code, run_id),
            )
            self._connection.execute(
                "UPDATE turns SET status = ?, updated_at = ? WHERE id = ?",
                (status, timestamp, run.turn_id),
            )
            settled_payload: dict[str, Any] = {
                "status": status,
                "settledAt": timestamp,
            }
            if reason_code is not None:
                settled_payload["reasonCode"] = reason_code
            events.append(
                self._append_event(
                    event_type="run.settled",
                    thread_id=run.thread_id,
                    branch_id=run.branch_id,
                    turn_id=run.turn_id,
                    run_id=run.id,
                    timestamp=timestamp,
                    payload=settled_payload,
                )
            )
        return tuple(events)

    def recover_incomplete_runs(self) -> RecoveryPlan:
        running_rows = self._connection.execute(
            "SELECT id FROM runs WHERE status = 'running' ORDER BY created_at, id"
        ).fetchall()
        for row in running_rows:
            self.terminalize_run(
                str(row["id"]),
                "failed",
                reason_code="runtime_interrupted",
                _finish_open_model_step=True,
            )

        queued_rows = self._connection.execute(
            """
            SELECT r.id, MIN(e.seq) AS first_event_seq
            FROM runs r
            JOIN events e ON e.run_id = r.id
            WHERE r.status = 'queued'
            GROUP BY r.id
            ORDER BY first_event_seq, r.id
            """
        ).fetchall()
        return RecoveryPlan(tuple(str(row["id"]) for row in queued_rows))

    def replay_events(self, after_seq: int, limit: int) -> tuple[list[JournalEvent], int]:
        return replay_events(self._connection, after_seq, limit)

    def latest_sequence(self) -> int:
        return latest_sequence(self._connection)

    def check_state(self) -> StateCheckReport:
        return check_state(self._connection, self.database_path)

    def create_state_backup(self, destination: Path | None = None) -> StateBackupReport:
        return create_state_backup(self._connection, self.database_path, destination)

    def repair_state_projections(
        self,
        backup_destination: Path | None = None,
    ) -> ProjectionRepairReport:
        return repair_state_projections(
            self._connection,
            self.database_path,
            backup_destination,
        )

    def rebuild_projections(self) -> None:
        rebuild_projection_tables(self._connection)

    def _append_event(
        self,
        *,
        event_type: str,
        thread_id: str | None = None,
        branch_id: str | None = None,
        turn_id: str | None = None,
        run_id: str | None = None,
        item_id: str | None = None,
        payload: dict[str, Any],
        timestamp: str,
    ) -> JournalEvent:
        return append_event(
            self._connection,
            event_type=event_type,
            thread_id=thread_id,
            branch_id=branch_id,
            turn_id=turn_id,
            run_id=run_id,
            item_id=item_id,
            payload=payload,
            timestamp=timestamp,
        )

    @staticmethod
    def _item_payload(
        *,
        item_id: str,
        turn_id: str,
        run_id: str,
        ordinal: int,
        kind: str,
        role: str | None,
        status: str,
        content: str,
        data: dict[str, Any],
        created_at: str,
        updated_at: str,
    ) -> dict[str, Any]:
        return {
            "id": item_id,
            "turnId": turn_id,
            "runId": run_id,
            "ordinal": ordinal,
            "kind": kind,
            "role": role,
            "status": status,
            "content": content,
            "data": data,
            "createdAt": created_at,
            "updatedAt": updated_at,
        }

    @classmethod
    def _item_payload_from_row(
        cls,
        row: sqlite3.Row,
        *,
        status: str | None = None,
        updated_at: str | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return cls._item_payload(
            item_id=str(row["id"]),
            turn_id=str(row["turn_id"]),
            run_id=str(row["run_id"]),
            ordinal=int(row["ordinal"]),
            kind=str(row["kind"]),
            role=str(row["role"]) if row["role"] is not None else None,
            status=status if status is not None else str(row["status"]),
            content=str(row["content"]),
            data=data if data is not None else json_loads(row["data_json"]),
            created_at=str(row["created_at"]),
            updated_at=updated_at if updated_at is not None else str(row["updated_at"]),
        )


def _validate_model_usage(step_ordinal: int, usage: ModelUsage) -> None:
    if not isinstance(step_ordinal, int) or isinstance(step_ordinal, bool) or step_ordinal < 1:
        raise ValueError("model usage Step ordinal must be a positive integer")
    for label, required_value in (
        ("input", usage.input_tokens),
        ("output", usage.output_tokens),
        ("total", usage.total_tokens),
    ):
        _validate_token_count(label, required_value)
    for label, optional_value in (
        ("cached input", usage.cached_input_tokens),
        ("reasoning output", usage.reasoning_output_tokens),
    ):
        if optional_value is not None:
            _validate_token_count(label, optional_value)
    if usage.cached_input_tokens is not None and usage.cached_input_tokens > usage.input_tokens:
        raise ValueError("cached input tokens cannot exceed input tokens")
    if (
        usage.reasoning_output_tokens is not None
        and usage.reasoning_output_tokens > usage.output_tokens
    ):
        raise ValueError("reasoning output tokens cannot exceed output tokens")


def _validate_model_step_metadata(
    step_ordinal: int,
    *,
    usage: ModelUsage | None,
    response_model_id: str | None,
    request_id: str | None,
) -> None:
    if usage is not None:
        _validate_model_usage(step_ordinal, usage)
    elif not isinstance(step_ordinal, int) or isinstance(step_ordinal, bool) or step_ordinal < 1:
        raise ValueError("model Step ordinal must be a positive integer")
    _validate_response_identifier("response model ID", response_model_id)
    _validate_response_identifier("request ID", request_id)


def _validate_response_identifier(label: str, value: str | None) -> None:
    if value is None:
        return
    if (
        not value
        or len(value) > 200
        or any(ord(character) < 32 or ord(character) == 127 for character in value)
    ):
        raise ValueError(f"{label} is invalid")


def _model_usage_payload(usage: ModelUsage) -> dict[str, int | None]:
    return {
        "inputTokens": usage.input_tokens,
        "cachedInputTokens": usage.cached_input_tokens,
        "outputTokens": usage.output_tokens,
        "reasoningOutputTokens": usage.reasoning_output_tokens,
        "totalTokens": usage.total_tokens,
    }


def _validate_token_count(label: str, value: object) -> None:
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 0
        or value > _SQLITE_MAX_INTEGER
    ):
        raise ValueError(f"model usage {label} tokens are invalid")
