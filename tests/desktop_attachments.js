"use strict";
// Exercise the real IPC/bridge with native thumbnail generation stubbed; never open files or launch a service.
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const root = path.join(__dirname, "..", "desktop"), platform = process.argv[2];
const nativePath = platform === "win32" ? path.win32 : path.posix;
const filename = (name) => nativePath.join(platform === "win32" ? "C:\\data" : "/data", name);
const handlers = new Map(), thumbnails = [], stats = [], files = new WeakMap();
const png = "data:image/png;base64,preview";
let window, bridge, mode = "ok", origin = "http://127.0.0.1:8123/";
class FakeWindow extends EventEmitter {
  constructor() {
    super(); window = this;
    this.webContents = new EventEmitter();
    this.webContents.setWindowOpenHandler = () => {};
  }
  loadURL() {}
}
const context = vm.createContext({
  __dirname: root, URL, process: { env: {}, platform },
  require(name) {
    if (name === "electron") return {
      app: { isPackaged: true, getPath: () => "/unused", requestSingleInstanceLock: () => false, quit() {} },
      BrowserWindow: FakeWindow,
      ipcMain: { on() {}, handle: (name, handler) => handlers.set(name, handler) },
      nativeImage: { async createThumbnailFromPath(file, size) {
        thumbnails.push({ file, size: JSON.parse(JSON.stringify(size)) });
        if (mode === "failed") throw Error("No thumbnail provider");
        return { isEmpty: () => mode === "empty", toDataURL: () => png };
      } },
    };
    if (name === "node:fs") return {
      readFileSync() { throw Error("No saved state"); },
      promises: { async stat(file) {
        stats.push(file);
        if (mode === "missing") throw Error("Missing file");
        return { isFile: () => mode !== "directory", size: mode === "large" ? 64_000_001 : 100 };
      } },
    };
    if (name === "node:path") return nativePath;
    if (name === "node:os") return require(name);
    if (name === "./package.json" || name === "./recovery") return {};
    if (name === "./notice") return { createNotices: () => ({ show() {}, clear() {}, resized() {}, clicked() {} }) };
    if (name === "node:child_process") return { spawn() { throw Error("Must not start a service"); } };
    throw Error(`Unexpected dependency: ${name}`);
  },
});
vm.runInContext(fs.readFileSync(path.join(root, "main.js"), "utf8"), context, { timeout: 1000 });
vm.runInContext("createWindow('http://127.0.0.1:8123/')", context, { timeout: 1000 });
vm.runInNewContext(fs.readFileSync(path.join(root, "preload.js"), "utf8"), {
  process: { platform },
  require(name) {
    assert.equal(name, "electron");
    return {
      contextBridge: { exposeInMainWorld: (_, value) => { bridge = value; } },
      webUtils: { getPathForFile(file) { if (!files.has(file)) throw Error("Not a File"); return files.get(file); } },
      ipcRenderer: { invoke(channel, ...args) {
        return handlers.get(channel)({ sender: window.webContents, senderFrame: { url: origin } }, ...args);
      } },
    };
  },
}, { timeout: 1000 });
const file = {};
files.set(file, filename("考勤统计-1.xls"));
(async () => {
  assert.equal(bridge.pathFor(file), filename("考勤统计-1.xls"));
  assert.equal(await bridge.thumbnailFor(file), platform === "linux" ? "" : png);
  if (platform !== "linux") assert.deepEqual(thumbnails[0], {
    file: filename("考勤统计-1.xls"), size: { width: 320, height: 180 },
  });
  for (const fail of ["missing", "directory", "large", "failed", "empty"]) {
    mode = fail;
    assert.equal(await bridge.thumbnailFor(file), "", fail);
  }
  mode = "ok";
  const before = stats.length, beforeThumbnails = thumbnails.length;
  assert.equal(await bridge.thumbnailFor({ path: filename("forged.xls") }), "");
  const pasted = {}; files.set(pasted, "");
  assert.equal(await bridge.thumbnailFor(pasted), "");
  const event = { sender: window.webContents, senderFrame: { url: origin } };
  const thumbnail = handlers.get("file-thumbnail");
  for (const invalid of [null, {}, 42, "relative.xls", filename("nul\0.xls"), "https://example.com/a.xls",
    "//remote/share/a.xls", "\\\\remote\\share\\a.xls", filename("run.exe"), filename("macro.xlsm")]) {
    assert.equal(await thumbnail(event, invalid), "");
  }
  await assert.rejects(thumbnail({ ...event, sender: {} }, filename("a.xls")), /Untrusted/);
  origin = "https://elsewhere.example/";
  assert.equal(await bridge.thumbnailFor(file), "", "untrusted IPC fails closed at the preload bridge");
  assert.equal(stats.length, before);
  assert.equal(thumbnails.length, beforeThumbnails);
  if (platform === "linux") assert.equal(stats.length, 0, "unsupported platforms need no native work");
  console.log("ok");
})().catch(error => { console.error(error); process.exitCode = 1; });
