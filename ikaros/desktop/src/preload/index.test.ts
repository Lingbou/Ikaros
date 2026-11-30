import { beforeEach, describe, expect, it, vi } from "vitest";

import type { IkarosDesktopApi } from "../shared/platform";

const electron = vi.hoisted(() => {
  let exposedApi: IkarosDesktopApi | undefined;
  return {
    contextBridge: {
      exposeInMainWorld: vi.fn((_key: string, api: IkarosDesktopApi) => {
        exposedApi = api;
      })
    },
    ipcRenderer: {
      invoke: vi.fn(),
      on: vi.fn(),
      removeListener: vi.fn()
    },
    webUtils: {
      getPathForFile: vi.fn((_file: File) => "/tmp/dropped.png")
    },
    exposedApi: () => exposedApi,
    reset: () => {
      exposedApi = undefined;
    }
  };
});

vi.mock("electron", () => ({
  contextBridge: electron.contextBridge,
  ipcRenderer: electron.ipcRenderer,
  webUtils: electron.webUtils
}));

describe("preload Runtime bridge", () => {
  beforeEach(() => {
    vi.resetModules();
    electron.reset();
  });

  it("forwards a bound file preview page and immutable change query through narrow channels", async () => {
    const preview = {
      ok: true as const,
      value: {
        threadId: "thread-1",
        path: "/workspace/report.md",
        status: "unavailable" as const,
        reason: "revision_changed" as const,
      },
    };
    const change = {
      ok: true as const,
      value: {
        threadId: "thread-1",
        toolCallItemId: "call-1",
        path: null,
        operation: "write" as const,
        recordedAt: null,
        before: null,
        after: null,
        status: "unavailable" as const,
        reason: "not_recorded" as const,
      },
    };
    electron.ipcRenderer.invoke.mockResolvedValueOnce(preview).mockResolvedValueOnce(change);
    await import("./index");
    const previewParams = {
      threadId: "thread-1",
      path: "report.md",
      sourceToolCallItemId: "call-1",
      offset: 2001,
      expectedRevision: "a".repeat(64),
    };
    const changeParams = { threadId: "thread-1", toolCallItemId: "call-1" };

    await expect(electron.exposedApi()?.runtime.previewFile(previewParams)).resolves.toEqual(preview);
    await expect(electron.exposedApi()?.runtime.getFileChange(changeParams)).resolves.toEqual(change);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:file-preview", previewParams,
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:file-change-get", changeParams,
    );
  });

  it("forwards attachment describe, thumbnail, and pasted-image channels", async () => {
    const descriptor = {
      path: "/tmp/a.png",
      kind: "image" as const,
      mimeType: "image/png",
      size: 3,
    };
    electron.ipcRenderer.invoke
      .mockResolvedValueOnce([descriptor])
      .mockResolvedValueOnce("data:image/png;base64,AAAA")
      .mockResolvedValueOnce(descriptor);
    await import("./index");
    const api = electron.exposedApi();
    const bytes = new Uint8Array([1, 2, 3]).buffer;
    const file = new File([bytes], "dropped.png", { type: "image/png" });

    await expect(api?.attachments.describe(["/tmp/a.png"])).resolves.toEqual([descriptor]);
    await expect(api?.attachments.thumbnail("/tmp/a.png")).resolves.toBe(
      "data:image/png;base64,AAAA",
    );
    await expect(api?.attachments.saveImage(bytes, "image/png")).resolves.toEqual(descriptor);
    expect(api?.attachments.pathForFile(file)).toBe("/tmp/dropped.png");
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:attachments:describe",
      ["/tmp/a.png"],
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:attachments:thumbnail",
      "/tmp/a.png",
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:attachments:save-image",
      bytes,
      "image/png",
    );
  });

  it("exposes aggregate token usage through its narrow IPC channel", async () => {
    const expected = {
      ok: true as const,
      value: {
        summary: {
          lifetimeTokens: 1_250,
          peakDailyTokens: 750,
          longestRunningTurnSec: 90,
          currentStreakDays: 2,
          longestStreakDays: 4
        },
        dailyUsageBuckets: [{ startDate: "2026-08-15", tokens: 750 }]
      }
    };
    electron.ipcRenderer.invoke.mockResolvedValueOnce(expected);
    await import("./index");

    await expect(electron.exposedApi()?.runtime.readUsage()).resolves.toEqual(expected);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith("ikaros:runtime:usage-read");
  });

  it("exposes Telegram channel management through narrow IPC channels", async () => {
    const listed = { ok: true as const, value: { channels: [] } };
    const configured = { ok: true as const, value: { channel: { id: "telegram" } } };
    const tested = { ok: true as const, value: { ok: true, reasonCode: null, bot: null } };
    const reset = { ok: true as const, value: { channel: { id: "telegram" } } };
    electron.ipcRenderer.invoke
      .mockResolvedValueOnce(listed)
      .mockResolvedValueOnce(configured)
      .mockResolvedValueOnce(tested)
      .mockResolvedValueOnce(reset);
    await import("./index");

    const api = electron.exposedApi();
    const configureParams = { channelId: "telegram" as const, enabled: false };
    const testParams = { channelId: "telegram" as const, token: "123:test" };
    const resetParams = { channelId: "telegram" as const };

    await expect(api?.runtime.listChannels()).resolves.toEqual(listed);
    await expect(api?.runtime.configureChannel(configureParams)).resolves.toEqual(configured);
    await expect(api?.runtime.testChannel(testParams)).resolves.toEqual(tested);
    await expect(api?.runtime.resetChannelBinding(resetParams)).resolves.toEqual(reset);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith("ikaros:runtime:channel-list");
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:channel-configure",
      configureParams
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:channel-test",
      testParams
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:channel-reset-binding",
      resetParams
    );
  });

  it("exposes DeepSeek model discovery through its narrow IPC channel", async () => {
    const expected = {
      ok: true as const,
      value: {
        models: [{ id: "deepseek-v4-flash", displayName: "DeepSeek V4 Flash", contextWindow: 32768 }]
      }
    };
    electron.ipcRenderer.invoke.mockResolvedValueOnce(expected);
    await import("./index");

    const api = electron.exposedApi();
    expect(api).toBeDefined();
    const params = { kind: "deepseek" as const, apiKey: "write-only-discovery-secret" };
    await expect(api?.runtime.discoverProviderModels(params)).resolves.toEqual(expected);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:provider-discover-models",
      params
    );
  });

  it("forwards the complete Thread workspace snapshot through one IPC argument", async () => {
    const expected = { ok: true as const, value: { thread: { id: "thread-1" } } };
    electron.ipcRenderer.invoke.mockResolvedValueOnce(expected);
    await import("./index");

    const params = {
      title: "Workspace chat",
      workspace: {
        id: "workspace-ikaros",
        name: "Ikaros",
        kind: "project" as const,
        rootUri: "C:\\Workspace\\github\\Ikaros",
      },
      clientRequestId: "thread-request-1",
    };
    await expect(electron.exposedApi()?.runtime.createThread(params)).resolves.toEqual(expected);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-create",
      params,
    );
  });

  it("exposes archived catalog and Thread lifecycle mutations through narrow channels", async () => {
    const expected = { ok: true as const, value: { changed: true } };
    electron.ipcRenderer.invoke.mockResolvedValue(expected);
    await import("./index");

    const runtime = electron.exposedApi()?.runtime;
    await runtime?.listThreads({ archived: true });
    await runtime?.renameThread({ threadId: "thread-1", title: "Renamed" });
    await runtime?.archiveThread("thread-1");
    await runtime?.unarchiveThread("thread-1");

    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-list",
      { archived: true },
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-rename",
      { threadId: "thread-1", title: "Renamed" },
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-archive",
      "thread-1",
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-unarchive",
      "thread-1",
    );
  });

  it("exposes Thread metadata, Agent tree, and paginated Turn history through narrow channels", async () => {
    const metadata = {
      ok: true as const,
      value: { thread: { id: "thread-1" }, snapshotSeq: 10 },
    };
    const tree = {
      ok: true as const,
      value: {
        rootThreadId: "thread-root",
        rootThread: { id: "thread-root" },
        agents: [],
      },
    };
    const history = {
      ok: true as const,
      value: { turns: [], nextCursor: null, hasMore: false, snapshotSeq: 10 },
    };
    electron.ipcRenderer.invoke
      .mockResolvedValueOnce(metadata)
      .mockResolvedValueOnce(tree)
      .mockResolvedValueOnce(history);
    await import("./index");

    const runtime = electron.exposedApi()?.runtime;
    const params = { threadId: "thread-1", branchId: "branch-1", limit: 50 };
    await expect(runtime?.getThread("thread-1")).resolves.toEqual(metadata);
    await expect(runtime?.getAgentTree("thread-1")).resolves.toEqual(tree);
    await expect(runtime?.listTurns(params)).resolves.toEqual(history);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:thread-get",
      "thread-1",
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:agent-tree",
      "thread-1",
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:turn-list",
      params,
    );
  });

  it("exposes explicit Memory lifecycle operations through five narrow IPC channels", async () => {
    const expected = { ok: true as const, value: {} };
    electron.ipcRenderer.invoke.mockResolvedValue(expected);
    await import("./index");

    const runtime = electron.exposedApi()?.runtime;
    const memoryId = `memory_${"1".repeat(32)}`;
    const createParams = {
      kind: "preference" as const,
      scope: { type: "global" as const, key: null },
      content: "Concise answers",
      clientRequestId: "memory-create-1",
      source: { type: "session_item" as const, itemId: `item_${"2".repeat(32)}` }
    };
    const correctParams = {
      memoryId,
      expectedRevision: 1,
      content: "Prefer concise answers.",
      clientRequestId: "memory-correct-1"
    };
    const forgetParams = {
      memoryId,
      expectedRevision: 2,
      clientRequestId: "memory-forget-1"
    };
    await runtime?.createMemory(createParams);
    await runtime?.correctMemory(correctParams);
    await runtime?.forgetMemory(forgetParams);
    await runtime?.listMemories({ scope: createParams.scope, limit: 25 });
    await runtime?.getMemory(memoryId);

    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:memory-create",
      createParams
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:memory-correct",
      correctParams
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:memory-forget",
      forgetParams
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:memory-list",
      { scope: createParams.scope, limit: 25 }
    );
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:runtime:memory-get",
      memoryId
    );
  });

  it("exposes the native workspace directory picker through one narrow channel", async () => {
    const workspace = {
      id: "workspace-ikaros",
      name: "Ikaros",
      kind: "project",
      rootUri: "C:\\Workspace\\github\\Ikaros",
    };
    electron.ipcRenderer.invoke.mockResolvedValueOnce(workspace);
    await import("./index");

    await expect(electron.exposedApi()?.workspace.chooseDirectory()).resolves.toEqual(workspace);
    expect(electron.ipcRenderer.invoke).toHaveBeenCalledWith(
      "ikaros:workspace:choose-directory",
    );
  });
});
