import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { RuntimeAgentTreeEntry } from "../../shared/runtime";
import { setUiLanguage } from "../i18n";
import { useAppStore } from "../store";
import { AgentTree } from "./AgentTree";

const initialState = useAppStore.getInitialState();

function rootThread() {
  return {
    id: "thread_root",
    title: "Root task",
    defaultBranchId: "branch_root",
    workspace: null,
    createdAt: "2026-11-30T00:00:00.000Z",
    updatedAt: "2026-11-30T00:00:01.000Z",
    archivedAt: null,
  };
}

function agent(
  threadId: string,
  parentThreadId: string,
  taskName: string,
  depth: number,
  overrides: Partial<RuntimeAgentTreeEntry> = {},
): RuntimeAgentTreeEntry {
  return {
    threadId,
    title: taskName,
    parentRunId: `run_${parentThreadId}`,
    parentThreadId,
    taskName,
    depth,
    role: "worker",
    nickname: taskName,
    archivedAt: null,
    latestRunId: `run_${threadId}`,
    status: "running" as const,
    providerId: "scripted",
    modelId: "scripted-v1",
    reasoningEffort: null,
    createdAt: "2026-11-30T00:00:00.000Z",
    updatedAt: "2026-11-30T00:00:01.000Z",
    pendingMailboxCount: 0,
    ...overrides,
  };
}

beforeEach(() => {
  setUiLanguage("en");
});

afterEach(() => {
  cleanup();
  useAppStore.setState(initialState, true);
});

describe("AgentTree", () => {
  it("orders nodes by depth and exposes status and execution profile", () => {
    const openThreadPanel = vi.fn();
    const root = rootThread();
    useAppStore.setState({
      panelThreadId: "thread_research",
      openThreadPanel,
      agentTree: {
        status: "ready",
        sourceThreadId: "thread_research",
        rootThreadId: root.id,
        rootThread: root,
        agents: [
          agent("thread_deep", "thread_research", "root/research/deep", 2, {
            title: "Deep research",
            nickname: "Deep research",
            reasoningEffort: "high",
          }),
          agent("thread_writer", root.id, "root/writer", 1, {
            title: "Writer",
            nickname: "Writer",
            status: "cancelled",
            archivedAt: "2026-11-30T00:01:00.000Z",
          }),
          agent("thread_research", root.id, "root/research", 1, {
            title: "Research",
            nickname: "Research",
            modelId: "scripted-v2",
            pendingMailboxCount: 2,
          }),
        ],
        budget: {
          maxTotalTokens: 10_000,
          maxModelCalls: 20,
          maxWallSeconds: 60,
          maxActiveAgents: 4,
        },
        resources: {
          inputTokens: 8_000,
          outputTokens: 2_000,
          cachedInputTokens: 0,
          reasoningOutputTokens: 0,
          totalTokens: 10_000,
          modelCalls: 5,
          elapsedSeconds: 12,
          runCount: 4,
          agentCount: 3,
          activeAgentCount: 2,
          activeRunCount: 2,
          pendingMailboxCount: 2,
        },
        exceededReasons: ["total_tokens"],
        error: null,
      },
    });

    render(<AgentTree />);

    expect(screen.getByRole("region", { name: "Agent tree" })).toBeInTheDocument();
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((button) => button.getAttribute("aria-label"))).toEqual([
      "Open Agent Root task",
      "Open Agent Research",
      "Open Agent Writer",
      "Open Agent Deep research",
    ]);
    expect(buttons.map((button) => button.getAttribute("data-agent-depth"))).toEqual([
      "0",
      "1",
      "1",
      "2",
    ]);
    expect(screen.getByText("scripted-v2")).toBeInTheDocument();
    expect(screen.getByText("high")).toBeInTheDocument();
    expect(screen.getByText("2 queued")).toBeInTheDocument();
    expect(screen.getByText("10,000 tokens · 5 calls · 12s · 2 active")).toBeInTheDocument();
    expect(screen.getByText("Limit 10,000 tokens · 20 calls · 60s · 4 active")).toBeInTheDocument();
    expect(screen.getByText("Tree budget reached")).toBeInTheDocument();
    expect(screen.getAllByLabelText("Running")).toHaveLength(2);
    expect(screen.getByLabelText("Closed")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open Agent Deep research" }));
    expect(openThreadPanel).toHaveBeenCalledWith("thread_deep");
  });

  it("loads the tree when a panel opens without cached tree state", async () => {
    const loadAgentTree = vi.fn(async () => undefined);
    useAppStore.setState({
      panelThreadId: "thread_child",
      loadAgentTree,
      agentTree: {
        status: "idle",
        sourceThreadId: null,
        rootThreadId: null,
        rootThread: null,
        agents: [],
        budget: null,
        resources: null,
        exceededReasons: [],
        error: null,
      },
    });

    render(<AgentTree />);

    await vi.waitFor(() => expect(loadAgentTree).toHaveBeenCalledWith("thread_child"));
  });

  it("retries a failed tree load for the current panel Thread", () => {
    const loadAgentTree = vi.fn(async () => undefined);
    useAppStore.setState({
      panelThreadId: "thread_child",
      loadAgentTree,
      agentTree: {
        status: "error",
        sourceThreadId: "thread_child",
        rootThreadId: null,
        rootThread: null,
        agents: [],
        budget: null,
        resources: null,
        exceededReasons: [],
        error: "offline",
      },
    });

    render(<AgentTree />);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(loadAgentTree).toHaveBeenCalledWith("thread_child");
  });
});
