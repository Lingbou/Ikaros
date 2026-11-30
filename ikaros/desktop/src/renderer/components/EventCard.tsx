import * as Tooltip from "@radix-ui/react-tooltip";
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  CircleX,
  Clipboard,
  FileDiff,
  FileOutput,
  FilePenLine,
  FileText,
  LoaderCircle,
  Search,
  SquareTerminal,
  Wrench,
} from "lucide-react";
import { memo } from "react";
import type {
  AgentNoticeEvent,
  AgentEvent,
  FileChangeEvent,
  StatusEvent,
  ToolCallEvent,
  ToolResultEvent,
} from "../domain";
import { resolveEventText } from "../eventCopy";
import { type Translate, useTranslation } from "../i18n";
import { useAppStore } from "../store";
import { ProcessSessionCard } from "./ProcessSessionCard";
import { cx, IconButton, Markdown } from "./ui";

function copyText(content: string) {
  void navigator.clipboard?.writeText(content);
}

const FILE_OPERATION_KEYS = {
  created: "events.file.created",
  modified: "events.file.modified",
  deleted: "events.file.deleted",
  renamed: "events.file.renamed",
} as const;

function isFileTool(toolName: string | undefined): toolName is "read" | "write" | "edit" {
  return toolName === "read" || toolName === "write" || toolName === "edit";
}

function isSearchTool(toolName: string | undefined): boolean {
  return toolName === "glob" || toolName === "grep" || toolName === "list";
}

function processCommand(event: ToolCallEvent): string | undefined {
  return event.toolName === "process_start" &&
    typeof event.arguments.command === "string"
    ? event.arguments.command
    : undefined;
}

function toolIcon(toolName: string) {
  if (toolName === "read") return <FileText size={14} />;
  if (toolName === "write") return <FileOutput size={14} />;
  if (toolName === "edit") return <FilePenLine size={14} />;
  if (isSearchTool(toolName)) return <Search size={14} />;
  if (toolName.startsWith("process_") || toolName.includes("extract")) {
    return <SquareTerminal size={14} />;
  }
  return <Wrench size={14} />;
}

function fileToolCallDetails(event: ToolCallEvent, t: Translate) {
  const path = typeof event.arguments.filePath === "string" ? event.arguments.filePath : "";
  const metadata: string[] = [];
  if (event.toolName === "read") {
    if (Number.isInteger(event.arguments.offset) && Number(event.arguments.offset) > 0) {
      metadata.push(t("events.tool.offset", { value: Number(event.arguments.offset) }));
    }
    if (Number.isInteger(event.arguments.limit) && Number(event.arguments.limit) > 0) {
      metadata.push(t("events.tool.limit", { value: Number(event.arguments.limit) }));
    }
  } else if (event.toolName === "edit" && event.arguments.replaceAll === true) {
    metadata.push(t("events.tool.replaceAll"));
  }
  return { path, metadata };
}

function searchToolCallDetails(event: ToolCallEvent) {
  const pattern = typeof event.arguments.pattern === "string" ? event.arguments.pattern : "";
  const metadata: string[] = [];
  if (typeof event.arguments.path === "string" && event.arguments.path) {
    metadata.push(event.arguments.path);
  }
  if (typeof event.arguments.include === "string" && event.arguments.include) {
    metadata.push(event.arguments.include);
  }
  return { path: pattern, metadata };
}

function searchToolResultDetails(event: ToolResultEvent, t: Translate): string[] {
  const details = event.details;
  if (!details) return [];
  const metadata: string[] = [];
  if (Number.isInteger(details.entryCount)) {
    metadata.push(t("events.result.entryCount", { count: details.entryCount as number }));
  }
  if (Number.isInteger(details.matchCount)) {
    metadata.push(t("events.result.matchCount", { count: details.matchCount as number }));
  }
  if (details.truncated === true) metadata.push(t("events.result.outputTruncated"));
  return metadata;
}

function memoryToolResultDetails(event: ToolResultEvent, t: Translate): string[] {
  const details = event.details;
  if (!details) return [];
  const metadata: string[] = [];
  if (Number.isInteger(details.count)) {
    metadata.push(t("events.result.memoryCount", { count: details.count as number }));
  }
  if (details.truncated === true) metadata.push(t("events.result.outputTruncated"));
  return metadata;
}

function fileToolResultDetails(event: ToolResultEvent, t: Translate): string[] {
  const details = event.details;
  if (!details) return [];
  const metadata: string[] = [];
  if (Number.isInteger(details.lineStart) && Number.isInteger(details.lineEnd)) {
    metadata.push(
      Number.isInteger(details.totalLines)
        ? t("events.result.readRange", {
            start: details.lineStart as number,
            end: details.lineEnd as number,
            total: details.totalLines as number,
          })
        : t("events.result.readPage", {
            start: details.lineStart as number,
            end: details.lineEnd as number,
          }),
    );
  } else if (Number.isInteger(details.bytesRead)) {
    metadata.push(t("events.result.bytesRead", { count: details.bytesRead as number }));
  }
  if (Number.isInteger(details.bytesWritten)) {
    metadata.push(t("events.result.bytesWritten", { count: details.bytesWritten as number }));
  }
  if (Number.isInteger(details.replacements)) {
    metadata.push(t("events.result.replacements", { count: details.replacements as number }));
  }
  if (details.truncated === true) metadata.push(t("events.result.outputTruncated"));
  return metadata;
}

interface ToolDisclosure {
  controlsId: string;
  expanded: boolean;
  onToggle: (toolCallId: string) => void;
}

function FileActions({
  path,
  toolName,
  toolCallItemId,
  running = false,
}: {
  path: string;
  toolName: string | undefined;
  toolCallItemId: string;
  running?: boolean;
}) {
  const { t } = useTranslation();
  const threadId = useAppStore((state) => state.selectedThreadId);
  const openFile = useAppStore((state) => state.openFile);
  if (!threadId || !path || !isFileTool(toolName)) return null;
  const canHaveChange = toolName === "write" || toolName === "edit";
  return (
    <div className="flex flex-wrap items-center gap-2 px-3.5 pb-2.5 pt-0.5">
      <button
        type="button"
        onClick={() => openFile({
          threadId, path, sourceToolCallItemId: toolCallItemId,
          ...(canHaveChange ? { toolCallItemId } : {}), view: "current",
        })}
        className="rounded-md px-2 py-1 text-[11px] font-medium text-[var(--muted-strong)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)]"
      >
        {t("files.current")}
      </button>
      {canHaveChange ? (
        <button
          type="button"
          disabled={running}
          onClick={() => openFile({
            threadId, path, sourceToolCallItemId: toolCallItemId, toolCallItemId, view: "change",
          })}
          className="rounded-md px-2 py-1 text-[11px] font-medium text-[var(--muted-strong)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)] disabled:opacity-40"
        >
          {t("files.change")}
        </button>
      ) : null}
    </div>
  );
}

function shortId(value: unknown): string | undefined {
  if (typeof value !== "string" || !value) return undefined;
  return value.length > 18 ? `${value.slice(0, 10)}…${value.slice(-4)}` : value;
}

function oneLine(value: unknown, max = 96): string {
  if (typeof value !== "string") return "";
  const single = value.replace(/\s+/g, " ").trim();
  return single.length > max ? `${single.slice(0, max)}…` : single;
}

function toolCallSummary(event: ToolCallEvent): string {
  const args = event.arguments;
  switch (event.toolName) {
    case "spawn_agent":
      return oneLine(args.task_name ?? args.message, 110);
    case "wait_agent":
      return oneLine(args.target, 90);
    case "send_message":
      return oneLine(args.message ?? args.target, 110);
    case "followup_task":
      return oneLine(args.message ?? args.target, 110);
    case "list_agents":
      return oneLine(args.pathPrefix ?? "all live agents", 90);
    case "interrupt_agent":
    case "close_agent":
      return oneLine(args.target, 90);
    case "thread_create":
      return oneLine(args.title ?? args.workspace, 90);
    case "thread_send": {
      const target = shortId(args.threadId);
      const content = oneLine(args.content, 60);
      return [target ? `→ ${target}` : "", content].filter(Boolean).join("  ");
    }
    case "thread_rename":
      return oneLine(args.title, 90);
    case "thread_archive":
      return [
        args.archived === false ? "unarchive" : "archive",
        shortId(args.threadId),
      ]
        .filter(Boolean)
        .join(" ");
    case "memory":
      return [oneLine(args.action, 12), oneLine(args.query ?? args.content, 70)]
        .filter(Boolean)
        .join("  ");
    default: {
      const json = oneLine(JSON.stringify(args ?? {}), 90);
      return json === "{}" ? "" : json;
    }
  }
}

function ToolCallCard({
  event,
  disclosure,
  sessionThreadId,
}: {
  event: ToolCallEvent;
  disclosure?: ToolDisclosure;
  sessionThreadId?: string;
}) {
  const { t } = useTranslation();
  const openThreadPanel = useAppStore((state) => state.openThreadPanel);
  const fileDetails = isFileTool(event.toolName) ? fileToolCallDetails(event, t) : undefined;
  const callTarget = fileDetails
    ?? (isSearchTool(event.toolName) ? searchToolCallDetails(event) : undefined);
  const command = processCommand(event);
  const summary = callTarget
    ? [callTarget.path || event.toolName, ...callTarget.metadata].filter(Boolean).join("  ·  ")
    : (command ?? toolCallSummary(event));
  const status = {
    running: {
      icon: <LoaderCircle size={13} className="animate-spin" />,
      label: t("events.running"),
      className: "text-[var(--accent)]",
    },
    success: {
      icon: <CheckCircle2 size={13} />,
      label: t(event.toolName === "process_start" ? "events.processStarted" : "events.complete"),
      className: "text-[#72d3a7]",
    },
    error: {
      icon: <CircleX size={13} />,
      label: t("events.failed"),
      className: "text-[#ff7f7f]",
    },
    interrupted: {
      icon: <AlertTriangle size={13} />,
      label: t("events.interrupted"),
      className: "text-[#d8a36f]",
    },
  }[event.status];
  const duration =
    typeof event.durationMs === "number" && event.durationMs > 0
      ? event.durationMs >= 1000
        ? `${(event.durationMs / 1000).toFixed(1)}s`
        : `${event.durationMs}ms`
      : undefined;

  const content = (
    <>
      <span className="flex size-4 shrink-0 items-center justify-center text-[var(--muted)]">
        {toolIcon(event.toolName)}
      </span>
      <span
        className="shrink-0 truncate text-[11px] leading-4 font-medium text-[var(--muted-strong)]"
        title={event.toolName}
      >
        {resolveEventText(event.label, t)}
      </span>
      <span
        data-command-preview={command ? "true" : undefined}
        className="min-w-0 flex-1 truncate text-[12px] leading-4 text-[var(--text)]"
        title={summary}
      >
        {summary}
      </span>
    </>
  );

  const contentClassName = "flex w-full min-w-0 items-center gap-2 text-left";
  const mainContent = disclosure ? (
    <button
      type="button"
      aria-expanded={disclosure.expanded}
      aria-controls={disclosure.controlsId}
      data-tool-call-id={event.id}
      onClick={() => disclosure.onToggle(event.id)}
      className={cx(contentClassName, "cursor-pointer")}
    >
      {content}
    </button>
  ) : (
    <div className={contentClassName} tabIndex={command ? 0 : undefined}>
      {content}
    </div>
  );

  const commandTrigger = command ? (
    <Tooltip.Root delayDuration={320}>
      <Tooltip.Trigger asChild>{mainContent}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side="bottom"
          align="start"
          sideOffset={7}
          collisionPadding={12}
          className="app-scrollbar z-[100] max-h-56 max-w-[min(680px,calc(100vw-32px))] overflow-auto whitespace-pre-wrap break-all rounded-lg border border-[var(--border)] bg-[var(--panel-raised)] px-3 py-2 font-mono text-[11px] leading-[17px] text-[var(--text)] shadow-xl"
        >
          {command}
          <Tooltip.Arrow className="fill-[var(--border)]" />
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  ) : (
    mainContent
  );

  return (
    <div className="group w-full min-w-0">
      <div className="flex w-full min-w-0 items-center gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-[var(--panel-hover)]">
        <div className="min-w-0 flex-1">{commandTrigger}</div>
        <span className="w-10 shrink-0 text-right font-mono text-[10px] leading-4 text-[var(--muted)]">
          {duration ?? ""}
        </span>
        <span
          data-tool-status="true"
          className={cx("flex size-4 shrink-0 items-center justify-center", status.className)}
          title={status.label}
        >
          {status.icon}
        </span>
        <span data-tool-action="true" className="flex size-6 shrink-0 items-center justify-center">
          {sessionThreadId ? (
            <button
              type="button"
              aria-label={t("events.openSession")}
              title={t("events.openSession")}
              onClick={() => openThreadPanel(sessionThreadId)}
              className="flex size-6 items-center justify-center rounded-md text-[var(--muted)] opacity-0 transition-opacity hover:bg-[var(--surface-hover)] hover:text-[var(--text)] focus-visible:opacity-100 group-hover:opacity-100"
            >
              <ArrowUpRight size={13} aria-hidden="true" />
            </button>
          ) : null}
        </span>
      </div>
      {fileDetails ? (
        <div className="pb-1 pl-8 pr-2">
          <FileActions path={fileDetails.path} toolName={event.toolName} toolCallItemId={event.id} running={event.status === "running"} />
        </div>
      ) : null}
    </div>
  );
}
function ToolResultCard({ event }: { event: ToolResultEvent }) {
  const { t } = useTranslation();
  const openThreadPanel = useAppStore((state) => state.openThreadPanel);
  const sessionThreadId = event.details?.threadId;
  const isFileResult = isFileTool(event.toolName);
  const isSearchResult = isSearchTool(event.toolName);
  const metadata = isFileResult
    ? fileToolResultDetails(event, t)
    : isSearchResult
      ? searchToolResultDetails(event, t)
      : event.toolName === "memory"
        ? memoryToolResultDetails(event, t)
        : [];
  if (event.toolName?.startsWith("process_") && event.details) {
    if (typeof event.details.exitCode === "number") metadata.push(t("events.result.exitCode", { code: event.details.exitCode }));
    if (event.details.processId) metadata.push(event.details.processId);
    if (event.details.truncated) metadata.push(t("events.result.outputTruncated"));
  }
  const presentation = {
    success: {
      icon: <Check size={13} className="mt-0.5 shrink-0 text-[#72d3a7]" />,
      className: "border-[#396b58]/40 bg-[#24463a]/15",
    },
    error: {
      icon: <AlertTriangle size={13} className="mt-0.5 shrink-0 text-[#ff8585]" />,
      className: "border-[#8b4444]/45 bg-[#4b2626]/18",
    },
    interrupted: {
      icon: <AlertTriangle size={13} className="mt-0.5 shrink-0 text-[#d8a36f]" />,
      className: "border-[#8b6a44]/45 bg-[#4b3b26]/18",
    },
  }[event.status];
  if (event.details?.processState === "running") {
    presentation.icon = <LoaderCircle size={13} className="mt-0.5 shrink-0 animate-spin text-[var(--muted)]" />;
    presentation.className = "border-[var(--border)] bg-[var(--panel)]";
  }
  return (
    <div
      className={cx(
        "ml-10 flex w-[calc(100%-2.5rem)] items-start gap-2.5 rounded-lg border px-3 py-2.5 text-left",
        presentation.className,
      )}
    >
      {presentation.icon}
      <div className="min-w-0 flex-1">
        <div className="text-[11px] leading-[16px] text-[var(--text)]">
          {resolveEventText(event.summary, t)}
        </div>
        {isFileResult && event.path ? (
          <div className="mt-1 truncate font-mono text-[11px] leading-4 text-[var(--muted)]" title={event.path}>
            {event.path}
          </div>
        ) : null}
        {metadata.length > 0 ? (
          <div className="mt-1 text-[11px] leading-4 text-[var(--muted)]">
            {metadata.join(" · ")}
          </div>
        ) : null}
        {isFileResult && event.errorCode ? (
          <div className="mt-1 font-mono text-[11px] leading-4 text-[var(--muted-strong)]">
            {t("events.result.errorCode", { code: event.errorCode })}
          </div>
        ) : null}
        {event.output && (!isFileResult || event.status !== "success") ? (
          <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-4 text-[var(--muted)]">
            {event.output}
          </pre>
        ) : null}
        {isFileResult && event.path ? (
          <FileActions path={event.path} toolName={event.toolName} toolCallItemId={event.toolCallId} />
        ) : null}
      </div>
      {sessionThreadId ? (
        <button
          type="button"
          aria-label={t("events.openSession")}
          title={t("events.openSession")}
          onClick={() => openThreadPanel(sessionThreadId)}
          className="flex size-6 shrink-0 items-center justify-center rounded-md text-[var(--muted)] transition-colors hover:bg-[var(--panel-hover)] hover:text-[var(--text)]"
        >
          <ArrowUpRight size={13} aria-hidden="true" />
        </button>
      ) : null}
    </div>
  );
}

function FileChangeCard({ event }: { event: FileChangeEvent }) {
  const { t } = useTranslation();
  return (
    <div className="flex w-full items-center gap-3 rounded-xl border border-[var(--border-soft)] bg-[var(--panel)] px-3.5 py-3 text-left">
      <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-[#72d3a7]/9 text-[#74d5aa]">
        <FileDiff size={15} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-mono text-[11px] leading-[16px] text-[var(--text)]">{event.path}</span>
        <span className="mt-0.5 block text-[11px] leading-4 text-[var(--muted)]">
          {t(FILE_OPERATION_KEYS[event.operation])}
        </span>
      </span>
      <span className="flex shrink-0 items-center gap-2 font-mono text-[11px] leading-4">
        <span className="text-[#72d3a7]">+{event.additions}</span>
        <span className="text-[#ff8585]">−{event.deletions}</span>
      </span>
    </div>
  );
}

function StatusRow({ event }: { event: StatusEvent }) {
  const { t } = useTranslation();
  const runStatus = useAppStore((state) => state.runStatus);
  const active = event.tone === "neutral" && (runStatus === "queued" || runStatus === "running");
  const colors = {
    neutral: "text-[var(--accent)]",
    success: "text-[#72d3a7]",
    warning: "text-[#ff9b68]",
    danger: "text-[#ff7f7f]",
  }[event.tone];
  const icon = active ? (
    <LoaderCircle size={11} className="animate-spin" />
  ) : event.tone === "warning" ? (
    <AlertTriangle size={11} />
  ) : event.tone === "danger" ? (
    <CircleX size={11} />
  ) : (
    <Check size={11} />
  );
  const iconLabel = active
    ? t("events.running")
    : event.tone === "warning"
      ? t("events.warning")
      : event.tone === "danger"
        ? t("events.error")
        : t("events.complete");
  return (
    <div data-tone={event.tone} className="flex items-center gap-2.5 px-1 py-1.5 text-[11px] leading-[16px] text-[var(--muted)]">
      <span
        role="img"
        aria-label={iconLabel}
        className={cx("flex size-5 items-center justify-center rounded-full bg-[var(--panel-hover)]", colors)}
      >
        {icon}
      </span>
      <span className="text-[var(--muted-strong)]">{resolveEventText(event.label, t)}</span>
      {event.detail ? (
        <span className="truncate text-[var(--muted)]">
          · {resolveEventText(event.detail, t)}
        </span>
      ) : null}
    </div>
  );
}

function AgentNoticeRow({ event }: { event: AgentNoticeEvent }) {
  const { t } = useTranslation();
  const openThreadPanel = useAppStore((state) => state.openThreadPanel);
  const completed = event.status === "completed";
  const cancelled = event.status === "cancelled";
  const label = t(
    completed
      ? "events.agentNotice.completed"
      : cancelled
        ? "events.agentNotice.cancelled"
        : "events.agentNotice.failed",
    { title: event.childTitle },
  );
  const color = completed
    ? "text-[#72d3a7]"
    : cancelled
      ? "text-[#d8a36f]"
      : "text-[#ff7f7f]";
  return (
    <div className="group flex w-full min-w-0 items-center gap-2 rounded-lg px-2 py-1.5 transition-colors hover:bg-[var(--panel-hover)]">
      <span className={cx("flex size-5 shrink-0 items-center justify-center", color)}>
        {completed ? (
          <CheckCircle2 size={13} aria-hidden="true" />
        ) : cancelled ? (
          <AlertTriangle size={13} aria-hidden="true" />
        ) : (
          <CircleX size={13} aria-hidden="true" />
        )}
      </span>
      <button
        type="button"
        onClick={() => openThreadPanel(event.childThreadId)}
        className="flex min-w-0 flex-1 items-center gap-2 text-left"
      >
        <span className="shrink-0 text-[11px] font-medium leading-4 text-[var(--muted-strong)]">
          {label}
        </span>
        {event.summary ? (
          <span className="truncate text-[11px] leading-4 text-[var(--muted)]" title={event.summary}>
            · {event.summary}
          </span>
        ) : null}
      </button>
      <button
        type="button"
        aria-label={t("events.openSession")}
        title={t("events.openSession")}
        onClick={() => openThreadPanel(event.childThreadId)}
        className="flex size-6 shrink-0 items-center justify-center rounded-md text-[var(--muted)] opacity-0 transition-opacity hover:bg-[var(--surface-hover)] hover:text-[var(--text)] focus-visible:opacity-100 group-hover:opacity-100"
      >
        <ArrowUpRight size={13} aria-hidden="true" />
      </button>
    </div>
  );
}

function UserMessageCard({ event }: { event: Extract<AgentEvent, { type: "message" }> }) {
  const { t } = useTranslation();

  return (
    <div className="group flex justify-end gap-1.5">
      <div className="flex items-start opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
        <IconButton label={t("events.copyMessage")} onClick={() => copyText(event.content)}>
          <Clipboard size={12} />
        </IconButton>
      </div>
      <div className="max-w-[78%] whitespace-pre-wrap rounded-[18px] rounded-br-md bg-[var(--panel-hover)] px-4 py-2.5 text-[14px] leading-[22px] text-[var(--text)]">
        {event.content}
      </div>
    </div>
  );
}

function AssistantMessageCard({ event }: { event: Extract<AgentEvent, { type: "message" }> }) {
  const { t } = useTranslation();

  return (
    <div className="group relative min-w-0">
      <Markdown content={event.content} streaming={event.status === "streaming"} />
      {event.status === "failed" ? (
        <div className="mt-1.5 flex items-center gap-1.5 text-[11px] leading-4 text-[#ff7f7f]">
          <CircleX size={11} />
          {t("events.failed")}
        </div>
      ) : null}
      {event.status === "interrupted" ? (
        <div className="mt-1.5 flex items-center gap-1.5 text-[11px] leading-4 text-[var(--text-muted)]">
          <AlertTriangle size={11} />
          {t("events.interrupted")}
        </div>
      ) : null}
      {event.status !== "streaming" ? (
        <div className="absolute -top-1 right-0 flex h-6 items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100">
          <IconButton label={t("events.copyResponse")} className="size-6" onClick={() => copyText(event.content)}>
            <Clipboard size={12} />
          </IconButton>
        </div>
      ) : null}
    </div>
  );
}

interface EventCardProps {
  event: AgentEvent;
  toolDisclosure?: ToolDisclosure;
  sessionThreadId?: string;
}

function EventCardView({ event, toolDisclosure, sessionThreadId }: EventCardProps) {
  if (event.type === "tool_call") {
    return (
      <ToolCallCard
        event={event}
        disclosure={toolDisclosure}
        sessionThreadId={sessionThreadId}
      />
    );
  }
  if (event.type === "tool_result") {
    return event.toolName?.startsWith("process_") && event.details?.processId
      ? <ProcessSessionCard event={event} />
      : <ToolResultCard event={event} />;
  }
  if (event.type === "file_change") return <FileChangeCard event={event} />;
  if (event.type === "status") return <StatusRow event={event} />;
  if (event.type === "agent_notice") return <AgentNoticeRow event={event} />;

  if (event.role === "user") {
    return <UserMessageCard event={event} />;
  }

  return <AssistantMessageCard event={event} />;
}

export const EventCard = memo(
  EventCardView,
  (previous, next) =>
    previous.event === next.event &&
    previous.toolDisclosure?.controlsId === next.toolDisclosure?.controlsId &&
    previous.toolDisclosure?.expanded === next.toolDisclosure?.expanded &&
    previous.toolDisclosure?.onToggle === next.toolDisclosure?.onToggle,
);
EventCard.displayName = "EventCard";
