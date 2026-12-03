// What the page cannot do by itself: ask the system for a folder, hear the application menu, raise a hand in the
// Dock when a turn ends in the background, show its own notice and come to the front when it is clicked, and
// know where a dropped file is. Everything else goes through the same local API the browser uses.
const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("freehandDesktop", {
  platform: process.platform,
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  setShortcuts: (keys) => ipcRenderer.invoke("set-shortcuts", keys),
  saveAs: (name) => ipcRenderer.invoke("save-as", String(name)),
  restartService: () => ipcRenderer.invoke("restart-service"),
  checkUpdates: () => ipcRenderer.invoke("check-updates"),
  saveUIState: (changes) => ipcRenderer.invoke("save-ui-state", changes),
  ackUIState: (changes) => ipcRenderer.invoke("ack-ui-state", changes),
  lastFolder: () => ipcRenderer.invoke("last-folder"),
  rememberFolder: (folder) => ipcRenderer.send("folder", folder === null ? null : String(folder)),
  attention: () => ipcRenderer.send("attention"),
  focus: () => ipcRenderer.send("focus"),
  notify: (title, body, id, look) => ipcRenderer.send("notify", String(title || ""), String(body || ""),
    String(id || ""), { ok: Boolean(look?.ok), dark: Boolean(look?.dark), lang: String(look?.lang || "") }),
  // a file dropped on the page or picked: its path on disk ("" for one that has none, such as pasted data)
  pathFor: (file) => { try { return webUtils.getPathForFile(file) || ""; } catch { return ""; } },
  thumbnailFor: async (file) => {
    try {
      const path = webUtils.getPathForFile(file);
      return path ? await ipcRenderer.invoke("file-thumbnail", path) : "";
    } catch { return ""; }
  },
  onCommand: (listener) => ipcRenderer.on("command", (event, name, value) => listener(name, value)),
});
