import type { IkarosRuntimeBridgeApi, RuntimeWorkspaceSummary } from "./runtime";

export type ColorSchemePreference = "system" | "light" | "dark";
export type UiLanguagePreference = "en" | "zh-CN";
export type UiFontPreference = "system" | "inter" | "sego-ui";
export type CodeFontPreference = "system-mono" | "cascadia-code" | "consolas";

export const DEFAULT_SIDEBAR_WIDTH = 260;
export const MIN_SIDEBAR_WIDTH = 220;
export const MAX_SIDEBAR_WIDTH = 520;
export const DEFAULT_THREAD_PANEL_WIDTH = 460;
export const MIN_THREAD_PANEL_WIDTH = 320;
export const MAX_THREAD_PANEL_WIDTH = 760;
/** The main conversation always keeps at least this much width beside the panel. */
export const THREAD_PANEL_MAIN_MIN_WIDTH = 520;
export const DEFAULT_PROFILE_USERNAME = "User";
export const MAX_PROFILE_USERNAME_LENGTH = 32;

export interface ThemePreferences {
  accent: string;
  background: string;
  foreground: string;
  uiFont: UiFontPreference;
  codeFont: CodeFontPreference;
  translucentSidebar: boolean;
  contrast: number;
}

export type ThemePreferencesPatch = Partial<ThemePreferences>;

export interface UiPreferences {
  colorScheme: ColorSchemePreference;
  language: UiLanguagePreference;
  username: string;
  sidebarCollapsed: boolean;
  sidebarWidth: number;
  reduceMotion: boolean;
  onboardingCompleted: boolean;
  darkTheme: ThemePreferences;
  lightTheme: ThemePreferences;
}

export type UiPreferencesPatch = Partial<
  Omit<UiPreferences, "darkTheme" | "lightTheme">
> & {
  darkTheme?: ThemePreferencesPatch;
  lightTheme?: ThemePreferencesPatch;
};

export interface WorkspaceEntrySelection {
  directories: RuntimeWorkspaceSummary[];
  files: string[];
}

export type DesktopAttachmentKind = "image" | "text";

export interface DesktopAttachmentDescriptor {
  path: string;
  kind: DesktopAttachmentKind;
  mimeType: string;
  size: number;
}

export interface IkarosDesktopApi {
  readonly runtime: IkarosRuntimeBridgeApi;
  readonly workspace: {
    chooseDirectory(): Promise<RuntimeWorkspaceSummary | null>;
    chooseEntries(): Promise<WorkspaceEntrySelection | null>;
  };
  readonly attachments: {
    describe(paths: string[]): Promise<DesktopAttachmentDescriptor[]>;
    thumbnail(path: string): Promise<string | null>;
    saveImage(bytes: ArrayBuffer, mimeType: string): Promise<DesktopAttachmentDescriptor>;
    pathForFile(file: File): string;
  };
  readonly preferences: {
    get(): Promise<UiPreferences>;
    update(patch: UiPreferencesPatch): Promise<UiPreferences>;
    onChanged(listener: (preferences: UiPreferences) => void): () => void;
  };
  readonly windowControls: {
    readonly usesCustomTitleBar: boolean;
    close(): Promise<void>;
    minimize(): Promise<void>;
    toggleMaximize(): Promise<void>;
  };
}

export const DEFAULT_DARK_THEME: Readonly<ThemePreferences> = Object.freeze({
  accent: "#339cff",
  background: "#181818",
  foreground: "#ffffff",
  uiFont: "system",
  codeFont: "system-mono",
  translucentSidebar: true,
  contrast: 60
});

const DEFAULT_LIGHT_THEME: Readonly<ThemePreferences> = Object.freeze({
  accent: "#087eea",
  background: "#f7f7f7",
  foreground: "#171717",
  uiFont: "system",
  codeFont: "system-mono",
  translucentSidebar: false,
  contrast: 60
});

export const DEFAULT_UI_PREFERENCES: Readonly<UiPreferences> = Object.freeze({
  colorScheme: "dark",
  language: "en",
  username: DEFAULT_PROFILE_USERNAME,
  sidebarCollapsed: false,
  sidebarWidth: DEFAULT_SIDEBAR_WIDTH,
  reduceMotion: false,
  onboardingCompleted: false,
  darkTheme: DEFAULT_DARK_THEME,
  lightTheme: DEFAULT_LIGHT_THEME
});

export function cloneUiPreferences(preferences: Readonly<UiPreferences>): UiPreferences {
  return {
    ...preferences,
    darkTheme: { ...preferences.darkTheme },
    lightTheme: { ...preferences.lightTheme }
  };
}

export function mergeUiPreferences(
  preferences: Readonly<UiPreferences>,
  patch: UiPreferencesPatch
): UiPreferences {
  return {
    ...preferences,
    ...patch,
    darkTheme: { ...preferences.darkTheme, ...patch.darkTheme },
    lightTheme: { ...preferences.lightTheme, ...patch.lightTheme }
  };
}

export const DESKTOP_IPC_CHANNELS = Object.freeze({
  runtime: {
    event: "ikaros:runtime:event",
    status: "ikaros:runtime:status",
    threadCreate: "ikaros:runtime:thread-create",
    threadRename: "ikaros:runtime:thread-rename",
    threadArchive: "ikaros:runtime:thread-archive",
    threadUnarchive: "ikaros:runtime:thread-unarchive",
    threadGet: "ikaros:runtime:thread-get",
    threadList: "ikaros:runtime:thread-list",
    agentTree: "ikaros:runtime:agent-tree",
    turnList: "ikaros:runtime:turn-list",
    turnStart: "ikaros:runtime:turn-start",
    runCancel: "ikaros:runtime:run-cancel",
    processRead: "ikaros:runtime:process-read",
    processStop: "ikaros:runtime:process-stop",
    runSteer: "ikaros:runtime:run-steer",
    eventReplay: "ikaros:runtime:event-replay",
    providerList: "ikaros:runtime:provider-list",
    providerConfigure: "ikaros:runtime:provider-configure",
    providerDiscoverModels: "ikaros:runtime:provider-discover-models",
    providerDisconnect: "ikaros:runtime:provider-disconnect",
    providerRemove: "ikaros:runtime:provider-remove",
    modelList: "ikaros:runtime:model-list",
    modelSetEnabled: "ikaros:runtime:model-set-enabled",
    modelSetLimits: "ikaros:runtime:model-set-limits",
    skillList: "ikaros:runtime:skill-list",
    skillSetEnabled: "ikaros:runtime:skill-set-enabled",
    memoryCreate: "ikaros:runtime:memory-create",
    memoryCorrect: "ikaros:runtime:memory-correct",
    memoryForget: "ikaros:runtime:memory-forget",
    memoryList: "ikaros:runtime:memory-list",
    memoryGet: "ikaros:runtime:memory-get",
    filePreview: "ikaros:runtime:file-preview",
    fileChangeGet: "ikaros:runtime:file-change-get",
    usageRead: "ikaros:runtime:usage-read",
    channelList: "ikaros:runtime:channel-list",
    channelConfigure: "ikaros:runtime:channel-configure",
    channelTest: "ikaros:runtime:channel-test",
    channelResetBinding: "ikaros:runtime:channel-reset-binding",
    runtimeInstall: "ikaros:runtime:install"
  },
  workspace: {
    chooseDirectory: "ikaros:workspace:choose-directory",
    chooseEntries: "ikaros:workspace:choose-entries"
  },
  attachments: {
    describe: "ikaros:attachments:describe",
    thumbnail: "ikaros:attachments:thumbnail",
    saveImage: "ikaros:attachments:save-image"
  },
  preferences: {
    changed: "ikaros:preferences:changed",
    get: "ikaros:preferences:get",
    update: "ikaros:preferences:update"
  },
  window: {
    close: "ikaros:window:close",
    minimize: "ikaros:window:minimize",
    toggleMaximize: "ikaros:window:toggle-maximize"
  }
} as const);
