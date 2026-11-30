import {
  RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
  type RuntimeAgentNotice,
  type RuntimeJournalEvent,
  type RuntimeThreadSummary,
  type RuntimeTurnHistory,
  type RuntimeWorkspaceSummary,
} from "../shared/runtime";
import type {
  AgentEvent,
  AppEventTextKind,
  Project,
  RuntimeRunProgress,
  RuntimeModelSelection,
  Thread,
  ToolResultEvent,
  Turn,
  TurnStatus,
} from "./domain";
import { appEventText, externalEventText } from "./domain";

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

const THREAD_SNAPSHOT_EVENTS = new Set([
  "thread.created",
  "thread.renamed",
  "thread.archived",
  "thread.unarchived",
]);

export function runtimeThreadSummaryFromEvent(
  event: RuntimeJournalEvent,
): RuntimeThreadSummary | undefined {
  if (!THREAD_SNAPSHOT_EVENTS.has(event.type) || !isRecord(event.payload.thread)) {
    return undefined;
  }
  const value = event.payload.thread;
  const workspace = value.workspace;
  if (
    typeof value.id !== "string" ||
    (value.title !== null && typeof value.title !== "string") ||
    typeof value.defaultBranchId !== "string" ||
    (workspace !== null &&
      (!isRecord(workspace) ||
        typeof workspace.id !== "string" ||
        typeof workspace.name !== "string" ||
        (workspace.kind !== "project" && workspace.kind !== "managed") ||
        (workspace.rootUri !== null && typeof workspace.rootUri !== "string"))) ||
    typeof value.createdAt !== "string" ||
    typeof value.updatedAt !== "string" ||
    (value.archivedAt !== null && typeof value.archivedAt !== "string")
  ) {
    return undefined;
  }
  return value as unknown as RuntimeThreadSummary;
}

export function projectRuntimeThread(summary: RuntimeThreadSummary): Thread {
  const workspace = summary.workspace ?? null;
  const projectId = workspace !== null && workspace.kind === "project" ? workspace.id : null;
  return {
    id: summary.id,
    projectId,
    title: summary.title ?? "",
    activeBranchId: summary.defaultBranchId,
    updatedAt: summary.updatedAt,
    branches: [
      {
        id: summary.defaultBranchId,
        threadId: summary.id,
        turns: [],
        createdAt: summary.createdAt
      }
    ]
  };
}

export function projectRuntimeThreads(summaries: RuntimeThreadSummary[]): Thread[] {
  return summaries.map(projectRuntimeThread);
}

function materializedItemEventType(status: string): "item.started" | "item.completed" {
  return status === "queued" || status === "running" || status === "streaming"
    ? "item.started"
    : "item.completed";
}

function agentNoticeEvent(notice: RuntimeAgentNotice, branchId: string): RuntimeJournalEvent {
  return {
    seq: notice.seq,
    schemaVersion: RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
    type: "agent.notice",
    threadId: notice.threadId,
    branchId,
    turnId: notice.turnId,
    runId: null,
    itemId: null,
    timestamp: notice.createdAt,
    payload: {
      childThreadId: notice.childThreadId,
      childRunId: notice.childRunId,
      childTitle: notice.childTitle,
      taskName: notice.taskName,
      status: notice.status,
      summary: notice.summary,
      content: "",
    },
  };
}

export function projectRuntimeThreadHistory(
  summary: RuntimeThreadSummary,
  turns: readonly RuntimeTurnHistory[],
): Thread {
  let projected = projectRuntimeThread(summary);
  for (const turn of [...turns].sort((left, right) => left.ordinal - right.ordinal)) {
    for (const run of turn.runs) {
      for (const item of run.items) {
        [projected] = applyRuntimeEvent([projected], {
          seq: 0,
          schemaVersion: RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
          type: materializedItemEventType(item.status),
          threadId: turn.threadId,
          branchId: turn.branchId,
          turnId: turn.id,
          runId: run.id,
          itemId: item.id,
          timestamp: item.updatedAt,
          payload: { item },
        });
      }
      [projected] = applyRuntimeEvent([projected], {
        seq: 0,
        schemaVersion: RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
        type:
          run.status === "completed" ||
          run.status === "failed" ||
          run.status === "cancelled"
            ? "run.settled"
            : "run.state_changed",
        threadId: turn.threadId,
        branchId: turn.branchId,
        turnId: turn.id,
        runId: run.id,
        itemId: null,
        timestamp: run.settledAt ?? turn.updatedAt,
        payload: {
          status: run.status, reasonCode: run.reasonCode,
          providerId: run.providerId, modelId: run.modelId,
          modelCalls: run.modelCalls,
          compactions: run.compactions,
          startedAt: run.startedAt, settledAt: run.settledAt, createdAt: run.createdAt,
        },
      });
    }
    for (const notice of turn.notices ?? []) {
      [projected] = applyRuntimeEvent([projected], agentNoticeEvent(notice, turn.branchId));
    }
  }
  const updatedAt = turns.reduce(
    (latest, turn) => {
      let current = turn.updatedAt.localeCompare(latest) > 0 ? turn.updatedAt : latest;
      for (const notice of turn.notices ?? []) {
        if (notice.createdAt.localeCompare(current) > 0) current = notice.createdAt;
      }
      return current;
    },
    summary.updatedAt,
  );
  return { ...projected, updatedAt };
}

export function projectRuntimeProjects(
  summaries: readonly RuntimeThreadSummary[],
): Project[] {
  const workspaces = new Map<string, RuntimeWorkspaceSummary>();
  for (const summary of summaries) {
    const workspace = summary.workspace ?? null;
    if (workspace && workspace.kind === "project" && !workspaces.has(workspace.id)) {
      workspaces.set(workspace.id, workspace);
    }
  }
  return [...workspaces.values()].map((workspace) => ({
    id: workspace.id,
    name: workspace.name,
    color: "var(--muted-strong)",
    ...(workspace.rootUri === null ? {} : { rootUri: workspace.rootUri }),
  }));
}

export function runtimeThreadWorkspaceFromEvent(
  event: RuntimeJournalEvent,
): RuntimeWorkspaceSummary | null | undefined {
  const thread = runtimeThreadSummaryFromEvent(event);
  if (!thread) return undefined;
  const workspace = thread.workspace;
  if (workspace === null) return null;
  if (
    !isRecord(workspace) ||
    typeof workspace.id !== "string" ||
    typeof workspace.name !== "string" ||
    (workspace.kind !== "project" && workspace.kind !== "managed") ||
    (workspace.rootUri !== null && typeof workspace.rootUri !== "string")
  ) {
    return undefined;
  }
  return workspace as unknown as RuntimeWorkspaceSummary;
}

function runtimeStatus(status: unknown): TurnStatus | undefined {
  if (status === "queued" || status === "running" || status === "completed" || status === "failed") {
    return status;
  }
  if (status === "cancelled") {
    return "interrupted";
  }
  return undefined;
}

function updateTurn(
  thread: Thread,
  branchId: string,
  turnId: string,
  update: (turn: Turn | undefined) => Turn
): Thread {
  return {
    ...thread,
    branches: thread.branches.map((branch) => {
      if (branch.id !== branchId) {
        return branch;
      }
      const existing = branch.turns.find((turn) => turn.id === turnId);
      const next = update(existing);
      return {
        ...branch,
        turns: existing
          ? branch.turns.map((turn) => (turn.id === turnId ? next : turn))
          : [...branch.turns, next]
      };
    })
  };
}

function upsertAgentEvent(
  thread: Thread,
  event: RuntimeJournalEvent,
  projected: AgentEvent
): Thread {
  if (!event.branchId || !event.turnId) {
    return thread;
  }
  return updateTurn(thread, event.branchId, event.turnId, (turn) => {
    const events = turn?.events ?? [];
    const existing = events.some((candidate) => candidate.id === projected.id);
    let nextEvents: AgentEvent[];
    if (existing) {
      nextEvents = events.map((candidate) =>
        candidate.id === projected.id ? projected : candidate
      );
    } else if (projected.type === "tool_result") {
      const toolCallIndex = events.findIndex(
        (candidate) =>
          candidate.type === "tool_call" && candidate.id === projected.toolCallId
      );
      nextEvents = [...events];
      nextEvents.splice(toolCallIndex < 0 ? events.length : toolCallIndex + 1, 0, projected);
    } else {
      nextEvents = [...events, projected];
    }
    return {
      id: event.turnId as string,
      branchId: event.branchId as string,
      runId: event.runId ?? turn?.runId,
      status: turn?.status ?? "running",
      reasonCode: turn?.reasonCode ?? null,
      events: nextEvents
    };
  });
}

function toolStatus(status: unknown): "running" | "success" | "error" | "interrupted" {
  if (status === "completed") return "success";
  if (status === "failed") return "error";
  if (status === "cancelled") return "interrupted";
  return "running";
}

const PROCESS_TOOL_LABELS = {
  process_start: "tool.startProcess", process_read: "tool.readProcess",
  process_wait: "tool.waitProcess", process_stop: "tool.stopProcess",
  process_write: "tool.writeProcess", process_resize: "tool.resizeProcess",
} as const satisfies Record<string, AppEventTextKind>;

function isProcessTool(name: string): name is keyof typeof PROCESS_TOOL_LABELS {
  return Object.hasOwn(PROCESS_TOOL_LABELS, name);
}

function processSummary(result: Record<string, unknown>, status: ToolResultEvent["status"]): AppEventTextKind {
  if (result.state === "running") return "result.processRunning";
  if (result.state === "terminated") return "result.processStopped";
  if (result.state === "unknown") return "result.processUnknown";
  return status === "success" ? "result.processCompleted" : status === "interrupted" ? "result.processInterrupted" : "result.processFailed";
}

function processDetails(result: Record<string, unknown>): ToolResultEvent["details"] {
  return {
    ...(typeof result.processId === "string" ? { processId: result.processId } : {}),
    ...(typeof result.background === "boolean" ? { background: result.background } : {}),
    ...(result.exitCode === null || Number.isSafeInteger(result.exitCode) ? { exitCode: result.exitCode as number | null } : {}),
    ...(["running", "exited", "terminated", "unknown"].includes(String(result.state)) ? { processState: result.state as "running" | "exited" | "terminated" | "unknown" } : {}),
    ...(result.supervise === "always" || result.supervise === "on-failure" ? { supervise: result.supervise } : {}),
    ...(Number.isSafeInteger(result.restartCount) ? { restartCount: result.restartCount as number } : {}),
    ...(typeof result.truncated === "boolean" ? { truncated: result.truncated } : {}),
    ...(Number.isSafeInteger(result.cursor) ? { cursor: result.cursor as number } : {}),
    ...(Number.isSafeInteger(result.nextCursor) ? { nextCursor: result.nextCursor as number } : {}),
    ...(typeof result.hasMore === "boolean" ? { hasMore: result.hasMore } : {}),
  };
}

const SEARCH_TOOL_LABELS = {
  glob: "tool.globFiles", grep: "tool.searchFiles", list: "tool.listDirectory",
} as const satisfies Record<string, AppEventTextKind>;

type SearchToolName = keyof typeof SEARCH_TOOL_LABELS;

function isSearchTool(name: string): name is SearchToolName {
  return Object.hasOwn(SEARCH_TOOL_LABELS, name);
}

const SEARCH_TOOL_RESULTS: Record<
  SearchToolName,
  Record<ToolResultEvent["status"], AppEventTextKind>
> = {
  glob: {
    success: "result.globCompleted",
    error: "result.globFailed",
    interrupted: "result.globInterrupted",
  },
  grep: {
    success: "result.searchCompleted",
    error: "result.searchFailed",
    interrupted: "result.searchInterrupted",
  },
  list: {
    success: "result.listCompleted",
    error: "result.listFailed",
    interrupted: "result.listInterrupted",
  },
};

const MEMORY_TOOL_NAME = "memory";
const SPAWN_AGENT_TOOL_NAME = "spawn_agent";
const WAIT_AGENT_TOOL_NAME = "wait_agent";
const SEND_MESSAGE_TOOL_NAME = "send_message";
const FOLLOWUP_TASK_TOOL_NAME = "followup_task";
const LIST_AGENTS_TOOL_NAME = "list_agents";
const INTERRUPT_AGENT_TOOL_NAME = "interrupt_agent";
const CLOSE_AGENT_TOOL_NAME = "close_agent";

const AGENT_TOOL_LABELS = {
  [SPAWN_AGENT_TOOL_NAME]: "tool.spawnAgent",
  [WAIT_AGENT_TOOL_NAME]: "tool.waitAgent",
  [SEND_MESSAGE_TOOL_NAME]: "tool.sendMessage",
  [FOLLOWUP_TASK_TOOL_NAME]: "tool.followupTask",
  [LIST_AGENTS_TOOL_NAME]: "tool.listAgents",
  [INTERRUPT_AGENT_TOOL_NAME]: "tool.interruptAgent",
  [CLOSE_AGENT_TOOL_NAME]: "tool.closeAgent",
} as const satisfies Record<string, AppEventTextKind>;

type AgentToolName = keyof typeof AGENT_TOOL_LABELS;

function isAgentTool(name: string): name is AgentToolName {
  return Object.hasOwn(AGENT_TOOL_LABELS, name);
}

const AGENT_TOOL_RESULTS: Record<
  AgentToolName,
  Record<ToolResultEvent["status"], AppEventTextKind>
> = {
  [SPAWN_AGENT_TOOL_NAME]: {
    success: "result.agentStarted",
    error: "result.agentSpawnFailed",
    interrupted: "result.agentSpawnFailed",
  },
  [WAIT_AGENT_TOOL_NAME]: {
    success: "result.agentWaitCompleted",
    error: "result.agentWaitFailed",
    interrupted: "result.agentWaitInterrupted",
  },
  [SEND_MESSAGE_TOOL_NAME]: {
    success: "result.agentMessageSent",
    error: "result.agentMessageFailed",
    interrupted: "result.agentMessageFailed",
  },
  [FOLLOWUP_TASK_TOOL_NAME]: {
    success: "result.agentFollowupStarted",
    error: "result.agentFollowupFailed",
    interrupted: "result.agentFollowupFailed",
  },
  [LIST_AGENTS_TOOL_NAME]: {
    success: "result.agentListed",
    error: "result.agentListFailed",
    interrupted: "result.agentListFailed",
  },
  [INTERRUPT_AGENT_TOOL_NAME]: {
    success: "result.agentInterrupted",
    error: "result.agentInterruptFailed",
    interrupted: "result.agentInterruptFailed",
  },
  [CLOSE_AGENT_TOOL_NAME]: {
    success: "result.agentClosed",
    error: "result.agentCloseFailed",
    interrupted: "result.agentCloseFailed",
  },
};

type MemoryAction = "save" | "search";

function memoryActionOf(result: Record<string, unknown>): MemoryAction | undefined {
  return result.action === "save" || result.action === "search" ? result.action : undefined;
}

const MEMORY_TOOL_RESULTS: Record<
  MemoryAction,
  Record<ToolResultEvent["status"], AppEventTextKind>
> = {
  save: {
    success: "result.memorySaved",
    error: "result.memorySaveFailed",
    interrupted: "result.memorySaveInterrupted",
  },
  search: {
    success: "result.memoryFound",
    error: "result.memorySearchFailed",
    interrupted: "result.memorySearchInterrupted",
  },
};

function projectMemoryResultDetails(
  result: Record<string, unknown>,
): ToolResultEvent["details"] | undefined {
  const details: NonNullable<ToolResultEvent["details"]> = {};
  if (Number.isInteger(result.count) && Number(result.count) >= 0) {
    details.count = Number(result.count);
  }
  if (typeof result.created === "boolean") details.created = result.created;
  if (typeof result.truncated === "boolean") details.truncated = result.truncated;
  return Object.keys(details).length > 0 ? details : undefined;
}

function projectSearchResultDetails(
  result: Record<string, unknown>,
): ToolResultEvent["details"] | undefined {
  const details: NonNullable<ToolResultEvent["details"]> = {};
  if (Number.isInteger(result.entryCount) && Number(result.entryCount) >= 0) {
    details.entryCount = Number(result.entryCount);
  }
  if (Number.isInteger(result.matchCount) && Number(result.matchCount) >= 0) {
    details.matchCount = Number(result.matchCount);
  }
  if (typeof result.truncated === "boolean") details.truncated = result.truncated;
  return Object.keys(details).length > 0 ? details : undefined;
}

const THREAD_TOOL_LABELS = {
  thread_list: "tool.listThreads",
  thread_read: "tool.readThread",
} as const satisfies Record<string, AppEventTextKind>;

type ThreadToolName = keyof typeof THREAD_TOOL_LABELS;

function isThreadTool(name: string): name is ThreadToolName {
  return Object.hasOwn(THREAD_TOOL_LABELS, name);
}

const THREAD_TOOL_RESULTS: Record<
  ThreadToolName,
  Record<ToolResultEvent["status"], AppEventTextKind>
> = {
  thread_list: {
    success: "result.threadListCompleted",
    error: "result.threadListFailed",
    interrupted: "result.threadListInterrupted",
  },
  thread_read: {
    success: "result.threadReadCompleted",
    error: "result.threadReadFailed",
    interrupted: "result.threadReadInterrupted",
  },
};

function projectThreadResultDetails(
  result: Record<string, unknown>,
): ToolResultEvent["details"] | undefined {
  const details: NonNullable<ToolResultEvent["details"]> = {};
  if (typeof result.truncated === "boolean") details.truncated = result.truncated;
  return Object.keys(details).length > 0 ? details : undefined;
}

const SESSION_TOOL_NAMES = new Set([
  SPAWN_AGENT_TOOL_NAME,
  WAIT_AGENT_TOOL_NAME,
  SEND_MESSAGE_TOOL_NAME,
  FOLLOWUP_TASK_TOOL_NAME,
  LIST_AGENTS_TOOL_NAME,
  INTERRUPT_AGENT_TOOL_NAME,
  CLOSE_AGENT_TOOL_NAME,
  "thread_create",
  "thread_send",
  "thread_archive",
  "thread_rename",
]);

function isSessionTool(name: string): boolean {
  return SESSION_TOOL_NAMES.has(name);
}

const SESSION_RESULT_STATUSES = new Set([
  "queued",
  "running",
  "completed",
  "failed",
  "cancelled",
]);

function projectSessionResultDetails(
  result: Record<string, unknown>,
): ToolResultEvent["details"] | undefined {
  const details: NonNullable<ToolResultEvent["details"]> = {};
  if (typeof result.threadId === "string" && result.threadId) {
    details.threadId = result.threadId;
  }
  if (typeof result.runId === "string" && result.runId) details.runId = result.runId;
  if (typeof result.status === "string" && SESSION_RESULT_STATUSES.has(result.status)) {
    details.childStatus = result.status as NonNullable<
      ToolResultEvent["details"]
    >["childStatus"];
  }
  if (typeof result.providerId === "string" && result.providerId) {
    details.providerId = result.providerId;
  }
  if (typeof result.modelId === "string" && result.modelId) {
    details.modelId = result.modelId;
  }
  if (typeof result.reasoningEffort === "string" && result.reasoningEffort) {
    details.reasoningEffort = result.reasoningEffort;
  }
  return Object.keys(details).length > 0 ? details : undefined;
}

type FileToolName = "read" | "write" | "edit";

function isFileToolName(name: string): name is FileToolName {
  return name === "read" || name === "write" || name === "edit";
}

const FILE_TOOL_LABELS: Record<FileToolName, AppEventTextKind> = {
  read: "tool.readFile",
  write: "tool.writeFile",
  edit: "tool.editFile",
};

const FILE_TOOL_RESULTS: Record<
  FileToolName,
  Record<ToolResultEvent["status"], AppEventTextKind>
> = {
  read: {
    success: "result.readCompleted",
    error: "result.readFailed",
    interrupted: "result.readInterrupted",
  },
  write: {
    success: "result.writeCompleted",
    error: "result.writeFailed",
    interrupted: "result.writeInterrupted",
  },
  edit: {
    success: "result.editCompleted",
    error: "result.editFailed",
    interrupted: "result.editInterrupted",
  },
};

function projectToolArguments(
  toolName: string,
  argumentsValue: Record<string, unknown>,
): Record<string, unknown> {
  if (!isFileToolName(toolName)) return argumentsValue;

  const projected: Record<string, unknown> = {};
  if (typeof argumentsValue.filePath === "string") {
    projected.filePath = argumentsValue.filePath;
  }
  if (toolName === "read") {
    if (Number.isInteger(argumentsValue.offset) && Number(argumentsValue.offset) > 0) {
      projected.offset = argumentsValue.offset;
    }
    if (Number.isInteger(argumentsValue.limit) && Number(argumentsValue.limit) > 0) {
      projected.limit = argumentsValue.limit;
    }
  } else if (toolName === "edit" && typeof argumentsValue.replaceAll === "boolean") {
    projected.replaceAll = argumentsValue.replaceAll;
  }
  return projected;
}

function projectFileResultDetails(
  result: Record<string, unknown>,
): ToolResultEvent["details"] | undefined {
  const details: NonNullable<ToolResultEvent["details"]> = {};
  const integerKeys = [
    "lineStart",
    "lineEnd",
    "totalLines",
    "nextOffset",
    "bytesRead",
    "bytesWritten",
    "replacements",
  ] as const;
  for (const key of integerKeys) {
    const value = result[key];
    if (Number.isInteger(value) && Number(value) >= 0) {
      details[key] = Number(value);
    }
  }
  if (typeof result.created === "boolean") details.created = result.created;
  if (typeof result.truncated === "boolean") details.truncated = result.truncated;
  return Object.keys(details).length > 0 ? details : undefined;
}

function safeFileResultOutput(value: unknown, status: ToolResultEvent["status"]): string {
  if (status === "success" || typeof value !== "string") return "";
  return value.slice(0, 2_000);
}

function projectThreadSnapshot(
  threads: Thread[],
  event: RuntimeJournalEvent
): Thread[] | undefined {
  const summary = runtimeThreadSummaryFromEvent(event);
  if (!summary) return undefined;
  if (summary.archivedAt !== null) {
    return threads.filter((thread) => thread.id !== summary.id);
  }
  const projected = projectRuntimeThread(summary);
  const exists = threads.some((thread) => thread.id === projected.id);
  return exists
    ? threads.map((thread) => (thread.id === projected.id ? { ...projected, branches: thread.branches } : thread))
    : [projected, ...threads];
}

export function applyRuntimeCatalogEvent(
  threads: Thread[],
  event: RuntimeJournalEvent,
): Thread[] {
  if (event.type === "model.input_prepared" || event.type === "model.response_finished") {
    return threads;
  }
  if (THREAD_SNAPSHOT_EVENTS.has(event.type)) {
    return projectThreadSnapshot(threads, event) ?? threads;
  }
  if (!event.threadId) {
    return threads;
  }
  return threads.map((thread) =>
    thread.id === event.threadId
      ? {
          ...thread,
          updatedAt:
            event.timestamp.localeCompare(thread.updatedAt) > 0
              ? event.timestamp
              : thread.updatedAt,
        }
      : thread,
  );
}

function progressFromEvent(previous: RuntimeRunProgress | undefined, event: RuntimeJournalEvent): RuntimeRunProgress | undefined {
  const snapshot = isRecord(event.payload.run) ? event.payload.run : event.payload;
  if (
    !previous && typeof snapshot.createdAt !== "string" &&
    event.type !== "run.state_changed" && event.type !== "run.settled" &&
    event.type !== "context.compacted"
  ) return undefined;
  const calls = event.type === "model.input_prepared" ? event.payload.stepOrdinal : snapshot.modelCalls;
  const compactions = event.type === "context.compacted"
    ? (previous?.compactions ?? 0) + 1
    : previous?.compactions;
  const compacting = event.type === "context.compacted"
    ? true
    : event.type === "run.settled"
      ? previous?.compacting
        ? false
        : undefined
    : event.type === "model.input_prepared" && previous?.compacting
      ? false
      : previous?.compacting;
  return {
    modelCalls: Number.isSafeInteger(calls) && Number(calls) >= 0
      ? Math.max(previous?.modelCalls ?? 0, Number(calls)) : previous?.modelCalls ?? 0,
    queuedAt: typeof snapshot.createdAt === "string" ? snapshot.createdAt : previous?.queuedAt ?? event.timestamp,
    startedAt: typeof snapshot.startedAt === "string" ? snapshot.startedAt : previous?.startedAt ??
      (event.payload.status === "running" ? event.timestamp : null),
    settledAt: typeof snapshot.settledAt === "string" ? snapshot.settledAt : previous?.settledAt ??
      (event.type === "run.settled" ? event.timestamp : null),
    ...(compactions === undefined ? {} : { compactions }),
    ...(compacting === undefined ? {} : { compacting }),
  };
}

function modelSelectionFromEvent(
  previous: RuntimeModelSelection | undefined,
  event: RuntimeJournalEvent,
): RuntimeModelSelection | undefined {
  const snapshot = isRecord(event.payload.run) ? event.payload.run : event.payload;
  return typeof snapshot.providerId === "string" && snapshot.providerId.trim() &&
    typeof snapshot.modelId === "string" && snapshot.modelId.trim()
    ? { providerId: snapshot.providerId, modelId: snapshot.modelId }
    : previous;
}

export function applyRuntimeEvent(threads: Thread[], event: RuntimeJournalEvent): Thread[] {
  if (event.type === "model.response_finished") {
    return threads;
  }
  if (THREAD_SNAPSHOT_EVENTS.has(event.type)) {
    return projectThreadSnapshot(threads, event) ?? threads;
  }
  if (!event.threadId || !event.branchId || !event.turnId) {
    return threads;
  }
  const thread = threads.find((candidate) => candidate.id === event.threadId);
  if (!thread) {
    return threads;
  }

  let next = thread;
  if (event.type === "agent.notice") {
    const payload = event.payload;
    const status = payload.status;
    if (
      typeof payload.childThreadId === "string" &&
      typeof payload.childTitle === "string" &&
      typeof payload.taskName === "string" &&
      typeof payload.summary === "string" &&
      (status === "completed" || status === "failed" || status === "cancelled")
    ) {
      next = upsertAgentEvent(thread, event, {
        id: `notice_${event.seq}`,
        turnId: event.turnId,
        type: "agent_notice",
        childThreadId: payload.childThreadId,
        childTitle: payload.childTitle,
        taskName: payload.taskName,
        status,
        summary: payload.summary,
        createdAt: event.timestamp,
      });
    }
  } else if (event.type === "item.started" || event.type === "item.completed") {
    const item = event.payload.item;
    if (isRecord(item) && item.kind === "message" && typeof item.role === "string") {
      if (
        typeof item.id === "string" &&
        typeof item.content === "string" &&
        (item.role === "user" || item.role === "assistant")
      ) {
        next = upsertAgentEvent(thread, event, {
          id: item.id,
          turnId: event.turnId,
          type: "message",
          role: item.role,
          content: item.content,
          status:
            event.type === "item.started"
              ? "streaming"
              : item.status === "cancelled"
                ? "interrupted"
              : item.status === "failed"
                ? "failed"
                : "complete",
          createdAt: typeof item.createdAt === "string" ? item.createdAt : event.timestamp
        });
      }
    } else if (
      isRecord(item) &&
      item.kind === "tool_call" &&
      typeof item.id === "string" &&
      isRecord(item.data) &&
      typeof item.data.toolName === "string" &&
      isRecord(item.data.arguments)
    ) {
      const toolName = item.data.toolName;
      next = upsertAgentEvent(thread, event, {
        id: item.id,
        turnId: event.turnId,
        type: "tool_call",
        toolName,
        label: isFileToolName(toolName)
          ? appEventText(FILE_TOOL_LABELS[toolName])
          : isProcessTool(toolName)
            ? appEventText(PROCESS_TOOL_LABELS[toolName])
            : isSearchTool(toolName)
              ? appEventText(SEARCH_TOOL_LABELS[toolName])
              : isThreadTool(toolName)
                ? appEventText(THREAD_TOOL_LABELS[toolName])
                : toolName === MEMORY_TOOL_NAME
                  ? appEventText("tool.memory")
                  : isAgentTool(toolName)
                    ? appEventText(AGENT_TOOL_LABELS[toolName])
                    : externalEventText(toolName),
        status: toolStatus(item.status),
        arguments: projectToolArguments(toolName, item.data.arguments),
        durationMs:
          typeof item.data.durationMs === "number" ? item.data.durationMs : undefined,
        createdAt: typeof item.createdAt === "string" ? item.createdAt : event.timestamp
      });
    } else if (
      isRecord(item) &&
      item.kind === "tool_result" &&
      typeof item.id === "string" &&
      isRecord(item.data) &&
      typeof item.data.toolCallItemId === "string" &&
      isRecord(item.data.result)
    ) {
      const status = toolStatus(item.status);
      const resultStatus = status === "running" ? "error" : status;
      const toolName =
        typeof item.data.toolName === "string"
          ? item.data.toolName
          : "tool";
      const fileTool = isFileToolName(toolName);
      const searchTool = isSearchTool(toolName);
      const threadTool = isThreadTool(toolName);
      const memoryAction =
        toolName === MEMORY_TOOL_NAME ? memoryActionOf(item.data.result) : undefined;
      const resultDetails = fileTool
        ? projectFileResultDetails(item.data.result)
        : isProcessTool(toolName)
          ? processDetails(item.data.result)
          : searchTool
            ? projectSearchResultDetails(item.data.result)
            : threadTool
              ? projectThreadResultDetails(item.data.result)
              : isSessionTool(toolName)
                ? projectSessionResultDetails(item.data.result)
                : memoryAction === undefined
                  ? undefined
                  : projectMemoryResultDetails(item.data.result);
      const path =
        fileTool && typeof item.data.result.path === "string"
          ? item.data.result.path
          : undefined;
      const errorCode =
        typeof item.data.result.errorCode === "string" &&
        /^[A-Za-z0-9_.-]{1,80}$/.test(item.data.result.errorCode)
          ? item.data.result.errorCode
          : undefined;
      next = upsertAgentEvent(thread, event, {
        id: item.id,
        turnId: event.turnId,
        type: "tool_result",
        toolCallId: item.data.toolCallItemId,
        toolName,
        status: resultStatus,
        summary: fileTool
          ? appEventText(FILE_TOOL_RESULTS[toolName][resultStatus])
          : isProcessTool(toolName)
            ? appEventText(processSummary(item.data.result, resultStatus))
            : searchTool
              ? appEventText(SEARCH_TOOL_RESULTS[toolName][resultStatus])
              : threadTool
                ? appEventText(THREAD_TOOL_RESULTS[toolName][resultStatus])
                : isAgentTool(toolName)
                  ? appEventText(AGENT_TOOL_RESULTS[toolName][resultStatus])
                  : memoryAction === undefined
                    ? externalEventText(toolName)
                    : appEventText(MEMORY_TOOL_RESULTS[memoryAction][resultStatus]),
        output: fileTool
          ? safeFileResultOutput(item.data.result.output, resultStatus)
          : typeof item.data.result.output === "string"
            ? item.data.result.output
            : "",
        ...(path === undefined ? {} : { path }),
        ...(errorCode === undefined ? {} : { errorCode }),
        ...(resultDetails === undefined ? {} : { details: resultDetails }),
        createdAt: typeof item.createdAt === "string" ? item.createdAt : event.timestamp
      });
    }
  } else if (event.type === "item.delta" && event.itemId && typeof event.payload.delta === "string") {
    next = updateTurn(thread, event.branchId, event.turnId, (turn) => ({
      id: event.turnId as string,
      branchId: event.branchId as string,
      runId: event.runId ?? turn?.runId,
      status: turn?.status ?? "running",
      reasonCode: turn?.reasonCode ?? null,
      events: (turn?.events ?? []).map((candidate) =>
        candidate.id === event.itemId && candidate.type === "message"
          ? { ...candidate, content: `${candidate.content}${event.payload.delta}` }
          : candidate
      )
    }));
  } else if (event.type === "run.state_changed" || event.type === "run.settled") {
    const status = runtimeStatus(event.payload.status);
    if (status) {
      next = updateTurn(thread, event.branchId, event.turnId, (turn) => ({
        id: event.turnId as string,
        branchId: event.branchId as string,
        runId: event.runId ?? turn?.runId,
        status,
        reasonCode:
          (status === "failed" || status === "interrupted") &&
          typeof event.payload.reasonCode === "string" &&
          /^[A-Za-z0-9_.-]{1,200}$/.test(event.payload.reasonCode)
            ? event.payload.reasonCode
            : null,
        events: turn?.events ?? []
      }));
    }
  } else if (event.type === "process.recorded") {
    const process = event.payload.process;
    if (isRecord(process) && typeof process.processId === "string") {
      const processState = process.state;
      const background = process.background;
      const exitCode = process.exitCode;
      const output = process.output;
      const truncated = process.truncated;
      const supervise = process.supervise;
      const restartCount = process.restartCount;
      next = updateTurn(thread, event.branchId, event.turnId, (turn) => ({
        id: event.turnId as string,
        branchId: event.branchId as string,
        runId: event.runId ?? turn?.runId,
        status: turn?.status ?? "running",
        reasonCode: turn?.reasonCode ?? null,
        events: (turn?.events ?? []).map((candidate) =>
          candidate.type === "tool_result" &&
          event.itemId !== null &&
          candidate.toolCallId === event.itemId &&
          candidate.details?.processId === process.processId
            ? {
                ...candidate,
                ...(typeof output === "string" ? { output } : {}),
                details: {
                  ...candidate.details,
                  ...(["running", "exited", "terminated", "unknown"].includes(String(processState))
                    ? { processState: processState as "running" | "exited" | "terminated" | "unknown" }
                    : {}),
                  ...(typeof background === "boolean" ? { background } : {}),
                  ...(typeof exitCode === "number" || exitCode === null
                    ? { exitCode: exitCode as number | null }
                    : {}),
                  ...(supervise === "always" || supervise === "on-failure" ? { supervise } : {}),
                  ...(typeof restartCount === "number" && Number.isSafeInteger(restartCount)
                    ? { restartCount }
                    : {}),
                  ...(typeof truncated === "boolean" ? { truncated } : {}),
                },
              }
            : candidate
        ),
      }));
    }
  }

  const priorTurn = thread.branches.find((branch) => branch.id === event.branchId)?.turns.find((turn) => turn.id === event.turnId);
  const sameRun = priorTurn?.runId === event.runId;
  const runProgress = progressFromEvent(sameRun ? priorTurn?.runProgress : undefined, event);
  const modelSelection = modelSelectionFromEvent(sameRun ? priorTurn?.modelSelection : undefined, event);
  if (runProgress || modelSelection) {
    next = updateTurn(next, event.branchId, event.turnId, (turn) => ({
      ...turn, id: event.turnId as string, branchId: event.branchId as string,
      runId: event.runId ?? turn?.runId, status: turn?.status ?? "queued",
      events: turn?.events ?? [],
      ...(runProgress ? { runProgress } : {}),
      ...(modelSelection ? { modelSelection } : {}),
    }));
  }
  if (next === thread) return threads;
  next = { ...next, updatedAt: event.timestamp };
  return threads.map((candidate) => (candidate.id === next.id ? next : candidate));
}

export function replayRuntimeEvents(
  threads: Thread[],
  events: RuntimeJournalEvent[]
): Thread[] {
  return events.reduce(applyRuntimeEvent, threads);
}
