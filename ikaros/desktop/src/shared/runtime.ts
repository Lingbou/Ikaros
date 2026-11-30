type RuntimeWorkspaceKind = "project" | "managed";

export interface RuntimeWorkspaceSummary {
  id: string;
  name: string;
  kind: RuntimeWorkspaceKind;
  rootUri: string | null;
}

export interface RuntimeThreadSummary {
  id: string;
  title: string | null;
  defaultBranchId: string;
  workspace: RuntimeWorkspaceSummary | null;
  createdAt: string;
  updatedAt: string;
  archivedAt: string | null;
}

export interface RuntimeJournalEvent {
  seq: number;
  schemaVersion: typeof RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION;
  type: RuntimeJournalEventType;
  threadId: string | null;
  branchId: string | null;
  turnId: string | null;
  runId: string | null;
  itemId: string | null;
  timestamp: string;
  payload: Record<string, unknown>;
}

interface RuntimeSkillDescriptor {
  name: string;
  description: string;
  location: string;
}

export interface RuntimeSkillSummary extends RuntimeSkillDescriptor {
  enabled: boolean;
}

export interface RuntimeSkillDiagnostic {
  entry: string;
  code: string;
  message: string;
}

export interface RuntimeSkillListResult {
  skills: RuntimeSkillSummary[];
  diagnostics: RuntimeSkillDiagnostic[];
}

export interface RuntimeSkillSetEnabledResult {
  skill: RuntimeSkillSummary;
}

export interface RuntimeSkillSetEnabledParams {
  name: string;
  enabled: boolean;
}

export type RuntimeMemoryKind =
  | "fact"
  | "preference"
  | "relationship"
  | "project";

export type RuntimeMemoryState = "active" | "forgotten";

export type RuntimeMemoryScope =
  | { type: "global"; key: null }
  | { type: "workspace"; key: string };

export interface RuntimeMemoryProvenance {
  sourceKind: "user_explicit" | "session_item" | "auto_extracted";
  threadId: string | null;
  turnId: string | null;
  itemId: string | null;
  status: "not_applicable" | "available" | "unavailable";
}

export interface RuntimeMemorySummary {
  id: string;
  kind: RuntimeMemoryKind;
  scope: RuntimeMemoryScope;
  revision: number;
  state: RuntimeMemoryState;
  preview: string | null;
  createdAt: string;
  updatedAt: string;
  forgottenAt: string | null;
}

export interface RuntimeMemoryRecord extends Omit<RuntimeMemorySummary, "preview"> {
  content: string | null;
  provenance: RuntimeMemoryProvenance;
}

export interface RuntimeMemoryCreateParams {
  kind: RuntimeMemoryKind;
  scope: RuntimeMemoryScope;
  content: string;
  clientRequestId: string;
  source?: RuntimeMemorySource;
}

interface RuntimeMemorySource {
  type: "session_item";
  itemId: string;
}

export interface RuntimeMemoryCorrectParams {
  memoryId: string;
  expectedRevision: number;
  content: string;
  clientRequestId: string;
}

export interface RuntimeMemoryForgetParams {
  memoryId: string;
  expectedRevision: number;
  clientRequestId: string;
}

export interface RuntimeMemoryMutationResult {
  memoryId: string;
  resultingRevision: number;
  created: boolean;
}

export type RuntimeMemoryCreateResult = RuntimeMemoryMutationResult;

export type RuntimeMemoryErrorReasonCode =
  (typeof RUNTIME_PROTOCOL_MANIFEST.errors.memoryOperation.reasonCodes)[number];

export type RuntimeMemoryRpcMethod =
  | "memory.create"
  | "memory.correct"
  | "memory.forget"
  | "memory.list"
  | "memory.get";

export const RUNTIME_MEMORY_ERROR_REASON_CODES_BY_METHOD = {
  "memory.create": [
    "memory_forgotten",
    "memory_idempotency_conflict",
    "memory_source_unavailable"
  ],
  "memory.correct": [
    "memory_not_found",
    "memory_revision_conflict",
    "memory_forgotten",
    "memory_idempotency_conflict"
  ],
  "memory.forget": [
    "memory_not_found",
    "memory_revision_conflict",
    "memory_forgotten",
    "memory_idempotency_conflict"
  ],
  "memory.list": [],
  "memory.get": ["memory_not_found"]
} as const satisfies Record<
  RuntimeMemoryRpcMethod,
  readonly RuntimeMemoryErrorReasonCode[]
>;

export interface RuntimeMemoryListParams {
  cursor?: string;
  limit?: number;
  scope?: RuntimeMemoryScope;
  kind?: RuntimeMemoryKind;
  state?: RuntimeMemoryState;
}

export interface RuntimeMemoryListPage {
  memories: RuntimeMemorySummary[];
  nextCursor: string | null;
  hasMore: boolean;
}

export interface RuntimeMemoryGetResult {
  memory: RuntimeMemoryRecord;
}

export interface RuntimeInitializeResult {
  protocolVersion: number;
  server: { name: string; version: string };
}

export type RuntimeHostStatusState =
  | "starting"
  | "connected"
  | "reconnecting"
  | "offline";

export interface RuntimeHostStatus {
  state: RuntimeHostStatusState;
  message: string | null;
}

export interface RuntimeThreadCreateResult {
  thread: RuntimeThreadSummary;
  event: RuntimeJournalEvent;
}

export interface RuntimeThreadCatalogParams {
  cursor?: string;
  limit?: number;
  archived?: boolean;
}

export interface RuntimeThreadListPage {
  threads: RuntimeThreadSummary[];
  nextCursor: string | null;
  hasMore: boolean;
  snapshotSeq: number;
}

export interface RuntimeThreadGetResult {
  thread: RuntimeThreadSummary;
  snapshotSeq: number;
}

export type RuntimeAgentRunStatus =
  | "idle"
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "cancelled";

export interface RuntimeAgentTreeEntry {
  threadId: string;
  title: string | null;
  parentRunId: string;
  parentThreadId: string;
  taskName: string;
  depth: number;
  role: string | null;
  nickname: string | null;
  archivedAt: string | null;
  latestRunId: string | null;
  status: RuntimeAgentRunStatus;
  providerId: string | null;
  modelId: string | null;
  reasoningEffort: string | null;
  createdAt: string;
  updatedAt: string;
  pendingMailboxCount: number;
}

export interface RuntimeAgentTreeBudget {
  maxTotalTokens: number | null;
  maxModelCalls: number | null;
  maxWallSeconds: number | null;
  maxActiveAgents: number | null;
}

export interface RuntimeAgentTreeResources {
  inputTokens: number;
  outputTokens: number;
  cachedInputTokens: number;
  reasoningOutputTokens: number;
  totalTokens: number;
  modelCalls: number;
  elapsedSeconds: number;
  runCount: number;
  agentCount: number;
  activeAgentCount: number;
  activeRunCount: number;
  pendingMailboxCount: number;
}

export interface RuntimeAgentTreeResult {
  rootThreadId: string;
  rootThread: RuntimeThreadSummary;
  agents: RuntimeAgentTreeEntry[];
  budget: RuntimeAgentTreeBudget;
  resources: RuntimeAgentTreeResources;
  exceededReasons: string[];
}

export interface RuntimeTurnListParams {
  threadId: string;
  branchId: string;
  cursor?: string;
  limit?: number;
}

export interface RuntimeItemHistory {
  id: string;
  turnId: string;
  runId: string;
  ordinal: number;
  kind: "message" | "tool_call" | "tool_result";
  role: "user" | "assistant" | "tool" | null;
  status: "streaming" | "running" | "completed" | "failed" | "cancelled";
  content: string;
  data: Record<string, unknown>;
  createdAt: string;
  updatedAt: string;
}

export interface RuntimeRunHistory {
  id: string;
  turnId: string;
  providerId: string;
  modelId: string;
  executionPolicy: "full_access";
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  reasonCode: string | null;
  createdAt: string;
  startedAt: string | null;
  settledAt: string | null;
  modelCalls: number;
  compactions: number;
  items: RuntimeItemHistory[];
}

export interface RuntimeAgentNotice {
  id: string;
  seq: number;
  threadId: string;
  turnId: string;
  childThreadId: string;
  childRunId: string;
  childTitle: string;
  taskName: string;
  status: "completed" | "failed" | "cancelled";
  summary: string;
  createdAt: string;
}

export interface RuntimeTurnHistory {
  id: string;
  threadId: string;
  branchId: string;
  ordinal: number;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
  createdAt: string;
  updatedAt: string;
  runs: RuntimeRunHistory[];
  notices?: RuntimeAgentNotice[];
}

export interface RuntimeTurnListPage {
  turns: RuntimeTurnHistory[];
  nextCursor: string | null;
  hasMore: boolean;
  snapshotSeq: number;
}

export interface RuntimeThreadCreateParams {
  title: string | null;
  workspace: RuntimeWorkspaceSummary | null;
  clientRequestId?: string;
}

export interface RuntimeThreadRenameParams {
  threadId: string;
  title: string | null;
}

export interface RuntimeThreadMutationResult {
  thread: RuntimeThreadSummary;
  changed: boolean;
  event: RuntimeJournalEvent | null;
}

type RuntimeAttachmentKind = "image" | "text";

export interface RuntimeAttachmentInput {
  kind: RuntimeAttachmentKind;
  path: string;
  mimeType: string;
}

export interface RuntimeTurnStartParams {
  threadId: string;
  branchId: string;
  content: string;
  providerId: string;
  modelId: string;
  clientRequestId?: string;
  attachments?: RuntimeAttachmentInput[];
}

export interface RuntimeTurnStartResult {
  threadId: string;
  branchId: string;
  turnId: string;
  runId: string;
}

export interface RuntimeCancelRunResult {
  accepted: boolean;
  runId: string;
  status: "queued" | "running" | "completed" | "failed" | "cancelled";
}

export interface RuntimeSteerRunParams {
  runId: string;
  content: string;
  expectedRunId: string;
  clientRequestId: string;
  attachments?: RuntimeAttachmentInput[];
}

export interface RuntimeSteerRunResult {
  accepted: boolean;
  runId: string;
  clientRequestId: string;
  status: "received" | "processed" | "unprocessed";
}

type RuntimeChannelStatus = "disabled" | "connecting" | "connected" | "error";

interface RuntimeChannelBot {
  id: string;
  username: string;
  name: string;
}

interface RuntimeChannelOwner {
  userId: string | null;
  username: string | null;
}

export interface RuntimeChannelSummary {
  id: string;
  status: RuntimeChannelStatus;
  enabled: boolean;
  configured: boolean;
  proxyConfigured: boolean;
  defaultProviderId: string | null;
  defaultModelId: string | null;
  bot: RuntimeChannelBot | null;
  owner: RuntimeChannelOwner | null;
  lastErrorCode: string | null;
}

export interface RuntimeChannelListResult {
  channels: RuntimeChannelSummary[];
}

export interface RuntimeChannelConfigureParams {
  channelId: "telegram";
  enabled?: boolean;
  token?: string | null;
  proxy?: string | null;
  defaultProviderId?: string | null;
  defaultModelId?: string | null;
}

export interface RuntimeChannelConfigureResult {
  channel: RuntimeChannelSummary;
}

export interface RuntimeChannelTestParams {
  channelId: "telegram";
  token?: string | null;
  proxy?: string | null;
}

export interface RuntimeChannelTestResult {
  ok: boolean;
  reasonCode: string | null;
  bot: RuntimeChannelBot | null;
}

export interface RuntimeChannelResetParams {
  channelId: "telegram";
}

export interface RuntimeChannelResetResult {
  channel: RuntimeChannelSummary;
}

interface RuntimeProcessRecord {
  processId: string;
  threadId: string;
  runId: string;
  command: string;
  cwd: string;
  background: boolean;
  supervise: "always" | "on-failure" | null;
  restartCount: number;
  lastRestartAt: string | null;
  state: "running" | "exited" | "terminated" | "unknown";
  exitCode: number | null;
  pid: number | null;
  pidStartedAt: string;
  startedAt: string;
  finishedAt: string | null;
  output: string;
  outputBytes: number;
  headBytes: number;
  tailStart: number;
  fileBytes: number;
  truncated: boolean;
  errorCode: string | null;
  invocationRedacted: boolean;
}

export interface RuntimeProcessReadParams {
  threadId: string;
  processId: string;
  cursor?: number;
  limit?: number;
}

export interface RuntimeProcessStopParams {
  threadId: string;
  processId: string;
}

export interface RuntimeProcessReadResult {
  processId: string;
  state: RuntimeProcessRecord["state"];
  exitCode: number | null;
  cwd: string;
  background: boolean;
  supervise: "always" | "on-failure" | null;
  restartCount: number;
  lastRestartAt: string | null;
  pid: number | null;
  startedAt: string;
  finishedAt: string | null;
  output: string;
  truncated: boolean;
  errorCode: string | null;
  cursor: number;
  nextCursor: number;
  hasMore: boolean;
}

export type RuntimeProcessStopResult = RuntimeProcessReadResult;

export interface RuntimeReplayResult {
  events: RuntimeJournalEvent[];
  latestSeq: number;
  nextAfterSeq: number;
  hasMore: boolean;
}

export interface RuntimeProviderSummary {
  id: string;
  displayName: string;
  origin: "builtin" | "custom";
  configured: boolean;
  credentialConfigured: boolean;
  health: "unknown" | "ready" | "error";
}

export interface RuntimeModelSummary {
  contextWindow: number;
  providerId: string;
  id: string;
  displayName: string;
  enabled: boolean;
  reasoningEffort: string | null;
  reasoningEfforts: string[];
}

export interface RuntimeModelInput {
  contextWindow: number;
  id: string;
  displayName: string;
  reasoningEfforts?: string[];
  reasoningEffort?: string | null;
}

export type RuntimeDiscoveredModel = RuntimeModelInput;

export interface RuntimeProviderDiscoverModelsParams {
  kind: "deepseek";
  apiKey: string;
}

export interface RuntimeProviderDiscoverModelsResult {
  models: RuntimeDiscoveredModel[];
}

export type RuntimeProviderConfigureParams =
  | {
      kind: "deepseek";
      apiKey: string;
      models: RuntimeModelInput[];
    }
  | {
      kind: "custom";
      providerId: string;
      displayName: string;
      baseUrl: string;
      apiKey?: string;
      headers?: Record<string, string>;
      models: RuntimeModelInput[];
    };

export interface RuntimeProviderConfigureResult {
  provider: RuntimeProviderSummary;
}

export interface RuntimeProviderRemoveResult {
  removed: boolean;
  providerId: string;
}

export interface RuntimeModelSetEnabledParams {
  providerId: string;
  modelId: string;
  enabled: boolean;
}

export interface RuntimeModelSetLimitsParams {
  providerId: string;
  modelId: string;
  contextWindow: number;
  reasoningEffort?: string | null;
  reasoningEfforts?: string[];
}

export interface RuntimeModelSetEnabledResult {
  model: RuntimeModelSummary;
}

interface RuntimeUsageSummary {
  lifetimeTokens: number | null;
  peakDailyTokens: number | null;
  longestRunningTurnSec: number | null;
  currentStreakDays: number;
  longestStreakDays: number;
}

export interface RuntimeUsageDailyBucket {
  startDate: string;
  tokens: number;
}

export interface RuntimeUsageReadResult {
  summary: RuntimeUsageSummary;
  dailyUsageBuckets: RuntimeUsageDailyBucket[];
}

export interface RuntimeFilePreviewParams {
  threadId: string;
  path: string;
  sourceToolCallItemId?: string;
  /** First logical line, 1-based; defaults to 1. */
  offset?: number;
  /** Required for later pages; use the first page's opaque revision. */
  expectedRevision?: string;
}

type RuntimeFilePreviewUnavailableReason =
  | "file_not_found"
  | "not_a_file"
  | "binary_file"
  | "unsupported_encoding"
  | "too_large"
  | "scan_limit"
  | "revision_changed"
  | "read_failed"
  | "protected_content";

export interface RuntimeFilePreviewText {
  threadId: string;
  path: string;
  status: "text";
  /** Opaque file metadata fingerprint, not a digest of the complete content. */
  revision: string;
  encoding: "utf-8";
  bom: boolean;
  content: string;
  lineStart: number;
  lineEnd: number;
  nextOffset: number | null;
  truncated: boolean;
  truncationReason: "byte_limit" | "line_limit" | "scan_limit" | null;
}

interface RuntimeFilePreviewUnavailable {
  threadId: string;
  path: string | null;
  status: "unavailable";
  reason: RuntimeFilePreviewUnavailableReason;
}

export type RuntimeFilePreviewResult = RuntimeFilePreviewText | RuntimeFilePreviewUnavailable;

export interface RuntimeFileChangeGetParams {
  threadId: string;
  toolCallItemId: string;
}

export interface RuntimeFileRevisionMetadata {
  exists: boolean;
  byteCount: number | null;
  /** SHA256 of captured raw bytes when available. */
  revision: string | null;
  encoding: "utf-8" | null;
  bom: boolean | null;
  newline: "lf" | "crlf" | "mixed" | null;
  lineCount: number | null;
}

type RuntimeFileChangeUnavailableReason =
  | "not_recorded"
  | "too_large"
  | "binary_file"
  | "unsupported_encoding"
  | "read_failed"
  | "protected_content"
  | "result_unknown";

export interface RuntimeFileChangeRecord {
  threadId: string;
  toolCallItemId: string;
  path: string;
  operation: "write" | "edit";
  recordedAt: string;
  before: RuntimeFileRevisionMetadata;
  after: RuntimeFileRevisionMetadata;
  status: "recorded";
  diff: string;
  additions: number;
  deletions: number;
}

interface RuntimeFileChangeUnavailable {
  threadId: string;
  toolCallItemId: string;
  path: string | null;
  operation: "write" | "edit";
  recordedAt: string | null;
  before: RuntimeFileRevisionMetadata | null;
  after: RuntimeFileRevisionMetadata | null;
  status: "unavailable";
  reason: RuntimeFileChangeUnavailableReason;
}

export type RuntimeFileChangeResult = RuntimeFileChangeRecord | RuntimeFileChangeUnavailable;

interface RuntimeRpcFailure {
  kind: "json_rpc";
  code: number;
  message: string;
  reasonCode?: RuntimeMemoryErrorReasonCode;
}

export type RuntimeInvocationResult<TResult> =
  | { ok: true; value: TResult }
  | { ok: false; error: RuntimeRpcFailure };

export interface IkarosRuntimeApi {
  listThreads(
    params?: RuntimeThreadCatalogParams
  ): Promise<RuntimeThreadListPage>;
  getThread(threadId: string): Promise<RuntimeThreadGetResult>;
  getAgentTree(threadId: string): Promise<RuntimeAgentTreeResult>;
  listTurns(params: RuntimeTurnListParams): Promise<RuntimeTurnListPage>;
  createThread(params: RuntimeThreadCreateParams): Promise<RuntimeThreadCreateResult>;
  renameThread(params: RuntimeThreadRenameParams): Promise<RuntimeThreadMutationResult>;
  archiveThread(threadId: string): Promise<RuntimeThreadMutationResult>;
  unarchiveThread(threadId: string): Promise<RuntimeThreadMutationResult>;
  startTurn(params: RuntimeTurnStartParams): Promise<RuntimeTurnStartResult>;
  cancelRun(runId: string): Promise<RuntimeCancelRunResult>;
  steerRun(params: RuntimeSteerRunParams): Promise<RuntimeSteerRunResult>;
  readProcess(params: RuntimeProcessReadParams): Promise<RuntimeProcessReadResult>;
  stopProcess(params: RuntimeProcessStopParams): Promise<RuntimeProcessStopResult>;
  replayEvents(afterSeq: number, limit?: number): Promise<RuntimeReplayResult>;
  listProviders(): Promise<{ providers: RuntimeProviderSummary[] }>;
  configureProvider(
    params: RuntimeProviderConfigureParams
  ): Promise<RuntimeProviderConfigureResult>;
  discoverProviderModels(
    params: RuntimeProviderDiscoverModelsParams
  ): Promise<RuntimeProviderDiscoverModelsResult>;
  disconnectProvider(providerId: "deepseek"): Promise<RuntimeProviderConfigureResult>;
  removeProvider(providerId: string): Promise<RuntimeProviderRemoveResult>;
  listModels(): Promise<{ models: RuntimeModelSummary[] }>;
  setModelEnabled(
    params: RuntimeModelSetEnabledParams
  ): Promise<RuntimeModelSetEnabledResult>;
  setModelLimits(params: RuntimeModelSetLimitsParams): Promise<RuntimeModelSetEnabledResult>;
  listSkills(): Promise<RuntimeSkillListResult>;
  setSkillEnabled(
    params: RuntimeSkillSetEnabledParams
  ): Promise<RuntimeSkillSetEnabledResult>;
  createMemory(params: RuntimeMemoryCreateParams): Promise<RuntimeMemoryCreateResult>;
  correctMemory(params: RuntimeMemoryCorrectParams): Promise<RuntimeMemoryMutationResult>;
  forgetMemory(params: RuntimeMemoryForgetParams): Promise<RuntimeMemoryMutationResult>;
  listMemories(params?: RuntimeMemoryListParams): Promise<RuntimeMemoryListPage>;
  getMemory(memoryId: string): Promise<RuntimeMemoryGetResult>;
  readUsage(): Promise<RuntimeUsageReadResult>;
  listChannels(): Promise<RuntimeChannelListResult>;
  configureChannel(
    params: RuntimeChannelConfigureParams
  ): Promise<RuntimeChannelConfigureResult>;
  testChannel(params: RuntimeChannelTestParams): Promise<RuntimeChannelTestResult>;
  resetChannelBinding(
    params: RuntimeChannelResetParams
  ): Promise<RuntimeChannelResetResult>;
  previewFile(params: RuntimeFilePreviewParams): Promise<RuntimeFilePreviewResult>;
  getFileChange(params: RuntimeFileChangeGetParams): Promise<RuntimeFileChangeResult>;
  onEvent(listener: (event: RuntimeJournalEvent) => void): () => void;
  onStatus(listener: (status: RuntimeHostStatus) => void): () => void;
}

/** Result of running the standalone Runtime installer from the desktop app. */
export interface RuntimeInstallResult {
  ok: boolean;
  output: string;
}

export interface IkarosRuntimeBridgeApi {
  listThreads(params?: RuntimeThreadCatalogParams): Promise<
    RuntimeInvocationResult<RuntimeThreadListPage>
  >;
  getThread(threadId: string): Promise<RuntimeInvocationResult<RuntimeThreadGetResult>>;
  getAgentTree(
    threadId: string
  ): Promise<RuntimeInvocationResult<RuntimeAgentTreeResult>>;
  listTurns(
    params: RuntimeTurnListParams
  ): Promise<RuntimeInvocationResult<RuntimeTurnListPage>>;
  createThread(
    params: RuntimeThreadCreateParams
  ): Promise<RuntimeInvocationResult<RuntimeThreadCreateResult>>;
  renameThread(
    params: RuntimeThreadRenameParams
  ): Promise<RuntimeInvocationResult<RuntimeThreadMutationResult>>;
  archiveThread(
    threadId: string
  ): Promise<RuntimeInvocationResult<RuntimeThreadMutationResult>>;
  unarchiveThread(
    threadId: string
  ): Promise<RuntimeInvocationResult<RuntimeThreadMutationResult>>;
  startTurn(
    params: RuntimeTurnStartParams
  ): Promise<RuntimeInvocationResult<RuntimeTurnStartResult>>;
  cancelRun(runId: string): Promise<RuntimeInvocationResult<RuntimeCancelRunResult>>;
  steerRun(params: RuntimeSteerRunParams): Promise<RuntimeInvocationResult<RuntimeSteerRunResult>>;
  readProcess(params: RuntimeProcessReadParams): Promise<RuntimeInvocationResult<RuntimeProcessReadResult>>;
  stopProcess(params: RuntimeProcessStopParams): Promise<RuntimeInvocationResult<RuntimeProcessStopResult>>;
  replayEvents(
    afterSeq: number,
    limit?: number
  ): Promise<RuntimeInvocationResult<RuntimeReplayResult>>;
  listProviders(): Promise<
    RuntimeInvocationResult<{ providers: RuntimeProviderSummary[] }>
  >;
  configureProvider(
    params: RuntimeProviderConfigureParams
  ): Promise<RuntimeInvocationResult<RuntimeProviderConfigureResult>>;
  discoverProviderModels(
    params: RuntimeProviderDiscoverModelsParams
  ): Promise<RuntimeInvocationResult<RuntimeProviderDiscoverModelsResult>>;
  disconnectProvider(
    providerId: "deepseek"
  ): Promise<RuntimeInvocationResult<RuntimeProviderConfigureResult>>;
  removeProvider(
    providerId: string
  ): Promise<RuntimeInvocationResult<RuntimeProviderRemoveResult>>;
  listModels(): Promise<RuntimeInvocationResult<{ models: RuntimeModelSummary[] }>>;
  setModelEnabled(
    params: RuntimeModelSetEnabledParams
  ): Promise<RuntimeInvocationResult<RuntimeModelSetEnabledResult>>;
  setModelLimits(params: RuntimeModelSetLimitsParams): Promise<RuntimeInvocationResult<RuntimeModelSetEnabledResult>>;
  listSkills(): Promise<RuntimeInvocationResult<RuntimeSkillListResult>>;
  setSkillEnabled(
    params: RuntimeSkillSetEnabledParams
  ): Promise<RuntimeInvocationResult<RuntimeSkillSetEnabledResult>>;
  createMemory(
    params: RuntimeMemoryCreateParams
  ): Promise<RuntimeInvocationResult<RuntimeMemoryCreateResult>>;
  correctMemory(
    params: RuntimeMemoryCorrectParams
  ): Promise<RuntimeInvocationResult<RuntimeMemoryMutationResult>>;
  forgetMemory(
    params: RuntimeMemoryForgetParams
  ): Promise<RuntimeInvocationResult<RuntimeMemoryMutationResult>>;
  listMemories(
    params?: RuntimeMemoryListParams
  ): Promise<RuntimeInvocationResult<RuntimeMemoryListPage>>;
  getMemory(
    memoryId: string
  ): Promise<RuntimeInvocationResult<RuntimeMemoryGetResult>>;
  readUsage(): Promise<RuntimeInvocationResult<RuntimeUsageReadResult>>;
  listChannels(): Promise<RuntimeInvocationResult<RuntimeChannelListResult>>;
  configureChannel(
    params: RuntimeChannelConfigureParams
  ): Promise<RuntimeInvocationResult<RuntimeChannelConfigureResult>>;
  testChannel(
    params: RuntimeChannelTestParams
  ): Promise<RuntimeInvocationResult<RuntimeChannelTestResult>>;
  resetChannelBinding(
    params: RuntimeChannelResetParams
  ): Promise<RuntimeInvocationResult<RuntimeChannelResetResult>>;
  installRuntime(): Promise<RuntimeInvocationResult<RuntimeInstallResult>>;
  previewFile(
    params: RuntimeFilePreviewParams
  ): Promise<RuntimeInvocationResult<RuntimeFilePreviewResult>>;
  getFileChange(
    params: RuntimeFileChangeGetParams
  ): Promise<RuntimeInvocationResult<RuntimeFileChangeResult>>;
  onEvent(listener: (event: RuntimeJournalEvent) => void): () => void;
  onStatus(listener: (status: RuntimeHostStatus) => void): () => void;
}
import {
  RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
  RUNTIME_PROTOCOL_MANIFEST,
  type RuntimeJournalEventType
} from "./generated/runtimeProtocol";

export {
  RUNTIME_ATTACHMENT_LIMITS,
  RUNTIME_HISTORY_STATUS_PREAMBLE,
  RUNTIME_INPUT_BUDGET_MEASUREMENT_VERSION,
  RUNTIME_JOURNAL_EVENT_SCHEMA_VERSION,
  RUNTIME_JOURNAL_EVENT_TYPES,
  RUNTIME_MEMORY_LIMITS,
  RUNTIME_OUTPUT_STYLE_CONTENT,
  RUNTIME_PROTOCOL_MANIFEST,
  RUNTIME_PROTOCOL_VERSION,
  RUNTIME_PROVIDER_TOOL_IDS,
  RUNTIME_RPC_METHODS,
  RUNTIME_SERVER_NAME,
  type RuntimeJournalEventType,
  type RuntimeProviderToolId,
  type RuntimeRpcMethod
} from "./generated/runtimeProtocol";
