// The notice card's page hears new notices and says whether it has cards, whether the pointer is over one and
// what was clicked; nothing more.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("freehandNotice", {
  onNotice: (listener) => ipcRenderer.on("notice", (event, note) => listener(note)),
  onClear: (listener) => ipcRenderer.on("clear", () => listener()),
  resize: (height) => ipcRenderer.send("notice-resize", Number(height) || 0),
  open: (id) => ipcRenderer.send("notice-open", String(id || "")),
  pointer: (over) => ipcRenderer.send("notice-pointer", Boolean(over)),
});
