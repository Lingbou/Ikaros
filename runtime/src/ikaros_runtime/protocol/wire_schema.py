"""Single-source schema registry for high-value harness wire DTOs."""

from __future__ import annotations

from typing import Any, Final

Schema = dict[str, Any]


def string() -> Schema:
    return {"kind": "string"}


def number() -> Schema:
    return {"kind": "number"}


def boolean() -> Schema:
    return {"kind": "boolean"}


def null() -> Schema:
    return {"kind": "null"}


def literal(value: str) -> Schema:
    return {"kind": "literal", "value": value}


def ref(name: str) -> Schema:
    return {"kind": "ref", "name": name}


def array(items: Schema) -> Schema:
    return {"kind": "array", "items": items}


def record() -> Schema:
    return {"kind": "record"}


def union(*options: Schema) -> Schema:
    return {"kind": "union", "options": list(options)}


def nullable(value: Schema) -> Schema:
    return union(value, null())


def object_type(
    fields: dict[str, Schema],
    *,
    optional: tuple[str, ...] = (),
) -> Schema:
    return {
        "kind": "object",
        "fields": {
            name: {"schema": schema, "optional": name in optional}
            for name, schema in fields.items()
        },
    }


RUN_STATUSES = (
    literal("queued"),
    literal("running"),
    literal("completed"),
    literal("failed"),
    literal("cancelled"),
)
AGENT_STATUSES = (literal("idle"), *RUN_STATUSES)
ITEM_STATUSES = (literal("streaming"), *RUN_STATUSES)

WIRE_TYPES: Final[dict[str, Schema]] = {
    "RuntimeWorkspaceKind": union(literal("project"), literal("managed")),
    "RuntimeWorkspaceSummary": object_type(
        {
            "id": string(),
            "name": string(),
            "kind": ref("RuntimeWorkspaceKind"),
            "rootUri": nullable(string()),
        }
    ),
    "RuntimeThreadSummary": object_type(
        {
            "id": string(),
            "title": nullable(string()),
            "workspace": nullable(ref("RuntimeWorkspaceSummary")),
            "createdAt": string(),
            "updatedAt": string(),
            "archivedAt": nullable(string()),
        }
    ),
    "RuntimeThreadCatalogParams": object_type(
        {
            "cursor": string(),
            "limit": number(),
            "archived": boolean(),
        },
        optional=("cursor", "limit", "archived"),
    ),
    "RuntimeThreadListPage": object_type(
        {
            "threads": array(ref("RuntimeThreadSummary")),
            "nextCursor": nullable(string()),
            "hasMore": boolean(),
            "snapshotSeq": number(),
        }
    ),
    "RuntimeThreadGetResult": object_type(
        {
            "thread": ref("RuntimeThreadSummary"),
            "snapshotSeq": number(),
        }
    ),
    "RuntimeAgentRunStatus": union(*AGENT_STATUSES),
    "RuntimeAgentTreeEntry": object_type(
        {
            "threadId": string(),
            "title": nullable(string()),
            "parentRunId": string(),
            "parentThreadId": string(),
            "taskName": string(),
            "depth": number(),
            "role": nullable(string()),
            "nickname": nullable(string()),
            "archivedAt": nullable(string()),
            "latestRunId": nullable(string()),
            "status": ref("RuntimeAgentRunStatus"),
            "providerId": nullable(string()),
            "modelId": nullable(string()),
            "reasoningEffort": nullable(string()),
            "createdAt": string(),
            "updatedAt": string(),
            "pendingMailboxCount": number(),
        }
    ),
    "RuntimeAgentTreeBudget": object_type(
        {
            "maxTotalTokens": nullable(number()),
            "maxModelCalls": nullable(number()),
            "maxWallSeconds": nullable(number()),
            "maxActiveAgents": nullable(number()),
        }
    ),
    "RuntimeAgentTreeResources": object_type(
        {
            "inputTokens": number(),
            "outputTokens": number(),
            "cachedInputTokens": number(),
            "reasoningOutputTokens": number(),
            "totalTokens": number(),
            "modelCalls": number(),
            "elapsedSeconds": number(),
            "runCount": number(),
            "agentCount": number(),
            "activeAgentCount": number(),
            "activeRunCount": number(),
            "pendingMailboxCount": number(),
        }
    ),
    "RuntimeAgentTreeResult": object_type(
        {
            "rootThreadId": string(),
            "rootThread": ref("RuntimeThreadSummary"),
            "agents": array(ref("RuntimeAgentTreeEntry")),
            "budget": ref("RuntimeAgentTreeBudget"),
            "resources": ref("RuntimeAgentTreeResources"),
            "exceededReasons": array(string()),
        }
    ),
    "RuntimeTurnListParams": object_type(
        {
            "threadId": string(),
            "cursor": string(),
            "limit": number(),
        },
        optional=("cursor", "limit"),
    ),
    "RuntimeItemHistory": object_type(
        {
            "id": string(),
            "turnId": string(),
            "runId": string(),
            "ordinal": number(),
            "kind": union(literal("message"), literal("tool_call"), literal("tool_result")),
            "role": union(literal("user"), literal("assistant"), literal("tool"), null()),
            "status": union(*ITEM_STATUSES),
            "content": string(),
            "data": record(),
            "createdAt": string(),
            "updatedAt": string(),
        }
    ),
    "RuntimeRunHistory": object_type(
        {
            "id": string(),
            "turnId": string(),
            "providerId": string(),
            "modelId": string(),
            "executionPolicy": literal("full_access"),
            "status": union(*RUN_STATUSES),
            "reasonCode": nullable(string()),
            "createdAt": string(),
            "startedAt": nullable(string()),
            "settledAt": nullable(string()),
            "modelCalls": number(),
            "compactions": number(),
            "items": array(ref("RuntimeItemHistory")),
        }
    ),
    "RuntimeAgentNotice": object_type(
        {
            "id": string(),
            "seq": number(),
            "threadId": string(),
            "turnId": string(),
            "childThreadId": string(),
            "childRunId": string(),
            "childTitle": string(),
            "taskName": string(),
            "status": union(literal("completed"), literal("failed"), literal("cancelled")),
            "summary": string(),
            "createdAt": string(),
        }
    ),
    "RuntimeTurnHistory": object_type(
        {
            "id": string(),
            "threadId": string(),
            "ordinal": number(),
            "status": union(*RUN_STATUSES),
            "createdAt": string(),
            "updatedAt": string(),
            "runs": array(ref("RuntimeRunHistory")),
            "notices": array(ref("RuntimeAgentNotice")),
        },
        optional=("notices",),
    ),
    "RuntimeTurnListPage": object_type(
        {
            "turns": array(ref("RuntimeTurnHistory")),
            "nextCursor": nullable(string()),
            "hasMore": boolean(),
            "snapshotSeq": number(),
        }
    ),
    "RuntimeThreadCreateParams": object_type(
        {
            "title": nullable(string()),
            "workspace": nullable(ref("RuntimeWorkspaceSummary")),
            "clientRequestId": string(),
        },
        optional=("clientRequestId",),
    ),
    "RuntimeThreadRenameParams": object_type(
        {
            "threadId": string(),
            "title": nullable(string()),
        }
    ),
    "RuntimeAttachmentKind": union(literal("image"), literal("text")),
    "RuntimeAttachmentInput": object_type(
        {
            "kind": ref("RuntimeAttachmentKind"),
            "path": string(),
            "mimeType": string(),
        }
    ),
    "RuntimeTurnStartParams": object_type(
        {
            "threadId": string(),
            "content": string(),
            "providerId": string(),
            "modelId": string(),
            "clientRequestId": string(),
            "attachments": array(ref("RuntimeAttachmentInput")),
        },
        optional=("clientRequestId", "attachments"),
    ),
    "RuntimeTurnStartResult": object_type(
        {
            "threadId": string(),
            "turnId": string(),
            "runId": string(),
        }
    ),
}


def wire_types() -> dict[str, Schema]:
    return WIRE_TYPES


__all__ = ["WIRE_TYPES", "wire_types"]
