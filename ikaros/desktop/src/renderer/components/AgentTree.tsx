import { GitBranch, LoaderCircle, RefreshCw } from "lucide-react";
import { useEffect } from "react";

import type { RuntimeAgentRunStatus, RuntimeAgentTreeEntry } from "../../shared/runtime";
import { useTranslation } from "../i18n";
import { useAppStore } from "../store";

function statusLabel(
  status: RuntimeAgentRunStatus | "closed",
  t: ReturnType<typeof useTranslation>["t"],
): string {
  switch (status) {
    case "closed":
      return t("agentTree.closed");
    case "idle":
      return t("agentTree.idle");
    case "queued":
      return t("agentTree.queued");
    case "running":
      return t("events.running");
    case "completed":
      return t("events.complete");
    case "failed":
      return t("events.failed");
    case "cancelled":
      return t("agentTree.cancelled");
  }
}

function statusColor(status: RuntimeAgentRunStatus | "closed"): string {
  switch (status) {
    case "closed":
      return "var(--muted)";
    case "idle":
      return "#6f7782";
    case "queued":
      return "#f5b84d";
    case "running":
    case "completed":
      return "#72d3a7";
    case "failed":
    case "cancelled":
      return "#ff8585";
  }
}

function agentDisplayName(entry: RuntimeAgentTreeEntry, fallback: string): string {
  return entry.nickname || entry.title || entry.taskName || fallback;
}

function AgentTreeRow({
  depth,
  label,
  path,
  status,
  providerId,
  modelId,
  reasoningEffort,
  pendingMailboxCount,
  selected,
  onSelect,
}: {
  depth: number;
  label: string;
  path: string;
  status?: RuntimeAgentRunStatus | "closed";
  providerId?: string | null;
  modelId?: string | null;
  reasoningEffort?: string | null;
  pendingMailboxCount?: number;
  selected: boolean;
  onSelect: () => void;
}) {
  const { t } = useTranslation();
  const readableStatus = status ? statusLabel(status, t) : null;
  return (
    <li>
      <button
        type="button"
        aria-label={t("agentTree.open", { name: label })}
        aria-current={selected ? "true" : undefined}
        data-agent-depth={depth}
        onClick={onSelect}
        className={`group flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left transition-colors ${
          selected
            ? "bg-[var(--panel-selected)] text-[var(--text)]"
            : "text-[var(--muted-strong)] hover:bg-[var(--panel-hover)] hover:text-[var(--text)]"
        }`}
        style={{ paddingInlineStart: `${8 + depth * 14}px` }}
      >
        {status ? (
          <span
            role="img"
            aria-label={readableStatus ?? undefined}
            title={readableStatus ?? undefined}
            className={`mt-1.5 size-1.5 shrink-0 rounded-full ${status === "running" ? "animate-pulse" : ""}`}
            style={{ backgroundColor: statusColor(status) }}
          />
        ) : (
          <span className="mt-1.5 size-1.5 shrink-0 rounded-full bg-[var(--muted)]/50" />
        )}
        <span className="min-w-0 flex-1">
          <span className="flex min-w-0 items-center gap-1.5">
            <span className={`truncate text-[11px] font-medium leading-4 ${status === "closed" ? "opacity-65" : ""}`}>
              {label}
            </span>
            {modelId ? (
              <span
                className="shrink-0 rounded bg-[var(--panel-raised)] px-1 py-0.5 text-[9px] leading-3 text-[var(--muted)]"
                title={providerId ? `${providerId}/${modelId}` : modelId}
              >
                {modelId}
              </span>
            ) : null}
            {reasoningEffort ? (
              <span className="shrink-0 rounded bg-[var(--panel-raised)] px-1 py-0.5 text-[9px] leading-3 text-[var(--muted)]">
                {reasoningEffort}
              </span>
            ) : null}
            {pendingMailboxCount ? (
              <span className="shrink-0 rounded bg-[var(--accent)]/15 px-1 py-0.5 text-[9px] leading-3 text-[var(--accent)]">
                {t("agentTree.mailbox", { count: pendingMailboxCount })}
              </span>
            ) : null}
          </span>
          <span className="mt-0.5 block truncate font-mono text-[9px] leading-3 text-[var(--muted)]">
            {path}
          </span>
        </span>
      </button>
    </li>
  );
}

/** Compact persisted Agent tree for switching between child Threads in the side panel. */
export function AgentTree() {
  const { t } = useTranslation();
  const panelThreadId = useAppStore((state) => state.panelThreadId);
  const agentTree = useAppStore((state) => state.agentTree);
  const openThreadPanel = useAppStore((state) => state.openThreadPanel);
  const loadAgentTree = useAppStore((state) => state.loadAgentTree);

  useEffect(() => {
    if (panelThreadId && agentTree.status === "idle") {
      void loadAgentTree(panelThreadId);
    }
  }, [agentTree.status, loadAgentTree, panelThreadId]);

  if (!panelThreadId || agentTree.status === "idle") return null;
  if (agentTree.status === "loading" && agentTree.agents.length === 0) {
    return (
      <div
        aria-label={t("agentTree.title")}
        className="flex h-8 shrink-0 items-center gap-2 border-b border-[var(--separator)] px-3 text-[10px] text-[var(--muted)]"
      >
        <LoaderCircle size={12} className="animate-spin" aria-hidden="true" />
        {t("agentTree.loading")}
      </div>
    );
  }
  if (agentTree.status === "error") {
    return (
      <div
        aria-label={t("agentTree.title")}
        className="flex h-9 shrink-0 items-center gap-2 border-b border-[var(--separator)] px-3 text-[10px] text-[var(--muted)]"
      >
        <span className="min-w-0 flex-1 truncate">{t("agentTree.loadFailed")}</span>
        <button
          type="button"
          onClick={() => void loadAgentTree(panelThreadId)}
          className="inline-flex h-6 items-center gap-1 rounded-md px-1.5 text-[10px] text-[var(--muted-strong)] hover:bg-[var(--panel-hover)] hover:text-[var(--text)]"
        >
          <RefreshCw size={10} aria-hidden="true" />
          {t("common.retry")}
        </button>
      </div>
    );
  }

  const rootThread = agentTree.rootThread;
  if (!rootThread || agentTree.agents.length === 0) return null;
  const rootName = rootThread.title || t("panel.untitled");
  const agents = [...agentTree.agents].sort(
    (left, right) =>
      left.depth - right.depth ||
      left.taskName.localeCompare(right.taskName) ||
      left.threadId.localeCompare(right.threadId),
  );

  return (
    <section
      aria-label={t("agentTree.title")}
      className="shrink-0 border-b border-[var(--separator)] bg-[color-mix(in_srgb,var(--panel)_34%,transparent)]"
    >
      <div className="flex h-7 items-center gap-1.5 px-3 text-[10px] font-medium text-[var(--muted)]">
        <GitBranch size={11} aria-hidden="true" />
        <span>{t("agentTree.title")}</span>
        <span className="ml-auto rounded-full bg-[var(--panel-raised)] px-1.5 py-0.5 text-[9px] leading-3">
          {agents.length}
        </span>
      </div>
      <ul className="max-h-[184px] overflow-y-auto p-1 pt-0">
        <AgentTreeRow
          depth={0}
          label={rootName}
          path={t("agentTree.root")}
          status={rootThread.archivedAt ? "closed" : undefined}
          selected={panelThreadId === rootThread.id}
          onSelect={() => openThreadPanel(rootThread.id)}
        />
        {agents.map((agent) => (
          <AgentTreeRow
            key={agent.threadId}
            depth={agent.depth}
            label={agentDisplayName(agent, t("agentTree.root"))}
            path={agent.taskName}
            status={agent.archivedAt ? "closed" : agent.status}
            providerId={agent.providerId}
            modelId={agent.modelId}
            reasoningEffort={agent.reasoningEffort}
            pendingMailboxCount={agent.pendingMailboxCount}
            selected={panelThreadId === agent.threadId}
            onSelect={() => openThreadPanel(agent.threadId)}
          />
        ))}
      </ul>
    </section>
  );
}
