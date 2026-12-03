"use strict";
// Exercise the real Electron handlers and preload bridge without a GUI, service, or model API.
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs"), path = require("node:path"), vm = require("node:vm");
const root = path.join(__dirname, "..", "desktop");
const platform = process.argv[2];
assert.ok(["darwin", "linux", "win32"].includes(platform));
const badges = [], listeners = new Map(), sent = [], notices = [];
let window, desktop;

class FakeWindow extends EventEmitter {
  constructor(options = {}) {
    super();
    this.options = options;
    if (options.title === "Freehand notice") notices.push(this); else window = this;
    this.focused = false;
    this.minimized = false;
    this.flashes = [];
    this.webContents = new EventEmitter();
    this.webContents.send = (...args) => sent.push([this, ...args]);
    this.visible = false;
    this.bounds = null;
    this.webContents.setWindowOpenHandler = () => {};
  }
  isFocused() { return this.focused; }
  isMinimized() { return this.minimized; }
  restore() { this.minimized = false; }
  show() {}
  focus() { this.focused = true; this.emit("focus"); }
  flashFrame(value) { this.flashes.push(value); }
  loadURL() {}
  loadFile(file) { this.file = file; }
  isDestroyed() { return false; }
  isVisible() { return this.visible; }
  showInactive() { this.visible = true; }
  hide() { this.visible = false; }
  setBounds(bounds) { this.bounds = bounds; }
  setIgnoreMouseEvents(ignore, options) { this.ignoring = [ignore, { ...options }]; }
  setAlwaysOnTop() {}
  setVisibleOnAllWorkspaces(visible, options) { this.allWorkspaces = [visible, { ...options }]; }
}
let cursor = { x: 10, y: 10 };
const screen = {
  getCursorScreenPoint: () => cursor,
  getDisplayNearestPoint: (point) => ({ workArea: point.x < 2000 ? { x: 0, y: 25, width: 1440, height: 875 }
    : { x: 2000, y: -400, width: 2560, height: 1415 } }),
};

const app = {
  isPackaged: true, getPath: () => "/unused",
  requestSingleInstanceLock: () => false, quit() {},
  ...(platform === "darwin" ? { dock: { setBadge: (value) => badges.push(value) } } : {}),
};
const context = vm.createContext({
  __dirname: root, URL, process: { env: {}, platform },
  require(name) {
    if (name === "electron") return {
      app, BrowserWindow: FakeWindow, screen,
      ipcMain: { on: (channel, handler) => listeners.set(channel, handler), handle() {} },
    };
    if (name === "node:fs") return { readFileSync() { throw new Error("No saved state"); } };
    if (name === "node:path" || name === "node:os") return require(name);
    if (name === "./package.json") return {};
    if (name === "./recovery") return {};
    if (name === "node:child_process") return {
      spawn() { throw new Error("Must not start a service"); },
    };
    if (name === "./notice") return require(path.join(root, "notice.js"));
    throw new Error(`Unexpected dependency: ${name}`);
  },
});
vm.runInContext(fs.readFileSync(path.join(root, "main.js"), "utf8"), context, { timeout: 1000 });
vm.runInNewContext(fs.readFileSync(path.join(root, "preload.js"), "utf8"), {
  process: { platform },
  require(name) {
    assert.equal(name, "electron");
    return {
      contextBridge: { exposeInMainWorld: (_, value) => { desktop = value; } }, webUtils: {},
      ipcRenderer: { send(channel, ...args) {
        listeners.get(channel)({ sender: window?.webContents,
          senderFrame: { url: "http://127.0.0.1:8123/" } }, ...args);
      } },
    };
  },
}, { timeout: 1000 });

desktop.attention();
desktop.focus();
assert.deepEqual(badges, [], "no window means no notification badge");
vm.runInContext("createWindow('http://127.0.0.1:8123/')", context, { timeout: 1000 });
for (let count = 1; count <= 12; count++) {
  desktop.attention();
  if (app.dock) assert.equal(badges.at(-1), String(count), "show the count, including multiple digits, not a dot");
  else assert.equal(window.flashes.at(-1), true, "keep other platforms' taskbar attention behavior");
}
window.focus();
if (app.dock) assert.equal(badges.at(-1), "", "returning to the app clears the badge instead of showing zero");
assert.equal(window.flashes.at(-1), false);
const badgeCalls = badges.length, flashCalls = window.flashes.length;
desktop.attention();
assert.equal(badges.length, badgeCalls, "foreground completions must not add unseen notifications");
assert.equal(window.flashes.length, flashCalls);
window.focused = false;
desktop.attention();
if (app.dock) assert.equal(badges.at(-1), "1", "a later background completion starts a fresh count");
else assert.equal(window.flashes.at(-1), true);
window.minimized = true;
desktop.focus();
assert.equal(window.minimized, false, "clicking a notification restores the minimized app");
assert.equal(window.isFocused(), true);
if (app.dock) assert.equal(badges.at(-1), "");
assert.equal(window.flashes.at(-1), false);
// Freehand's own notice: a card in the corner, never taking focus, that opens its session when clicked.
(async () => {
  const tick = () => new Promise((resolve) => setImmediate(resolve));
  window.focused = false;
  desktop.notify("Fix the build", "The model is done.", "s1", { ok: true, dark: true, lang: "zh-CN" });
  assert.equal(notices.length, 1, "the first notice opens its window");
  const card = notices[0];
  assert.equal(card.options.focusable, false, "it never takes focus from what the person is doing");
  assert.equal(card.options.transparent, true);
  assert.equal(card.options.webPreferences.autoplayPolicy, "no-user-gesture-required", "its chime needs no click");
  assert.ok(card.file.endsWith("notice.html"));
  if (platform === "darwin") assert.equal(card.options.type, "panel");
  else assert.equal(card.options.type, undefined, "non-macOS notice windows must not set macOS panel type");
  assert.deepEqual(card.allWorkspaces, [true, { visibleOnFullScreen: true, skipTransformProcessType: true }],
    "keep the app in the Dock on macOS while showing notices across spaces");
  card.webContents.emit("did-finish-load");
  await tick();
  const [, channel, note] = sent.at(-1);
  assert.equal(channel, "notice");
  assert.deepEqual({ ...note }, { title: "Fix the build", body: "The model is done.", id: "s1", ok: true, dark: true,
                                  lang: "zh-CN" });
  assert.equal(card.visible, false, "shown once its page says how tall it is");
  listeners.get("notice-resize")({ sender: window.webContents }, 500);
  assert.equal(card.visible, false, "only the notice page sizes the notice");
  assert.deepEqual(card.ignoring, [true, { forward: true }], "where no card is, the pointer passes through");
  listeners.get("notice-resize")({ sender: card.webContents }, 1);
  assert.equal(card.visible, true);
  assert.deepEqual({ ...card.bounds }, { x: 1440 - 384 - 6, y: 31, width: 384, height: 320 }, "the top right corner");
  listeners.get("notice-pointer")({ sender: card.webContents }, true);
  assert.deepEqual(card.ignoring, [false, { forward: true }], "over a card, the pointer is the notice's");
  listeners.get("notice-pointer")({ sender: window.webContents }, false);
  assert.equal(card.ignoring[0], false, "only the notice page says where the pointer is");
  listeners.get("notice-pointer")({ sender: card.webContents }, false);
  assert.equal(card.ignoring[0], true);
  cursor = { x: 2100, y: 0 };                         // the person moved to another screen
  desktop.notify("Second", "The model is done.", "s2", {});
  await tick();
  listeners.get("notice-resize")({ sender: card.webContents }, 1);
  assert.equal(notices.length, 1, "later notices share the window");
  assert.equal(card.bounds.x, 1440 - 384 - 6,
    "a window that shows stays where it is: moving it can leave a stale frame");
  listeners.get("notice-open")({ sender: card.webContents }, "s1");
  assert.equal(window.isFocused(), true, "clicking the notice brings the app forward");
  assert.deepEqual(sent.filter(([to]) => to === window).at(-1).slice(1), ["command", "session", "s1"],
    "and opens the session it is about");
  assert.deepEqual(sent.at(-2).slice(1), ["clear"], "back in the app, the notices go");
  listeners.get("notice-resize")({ sender: card.webContents }, 0);
  assert.equal(card.visible, false, "with no card left the window hides");
  window.focused = false;
  desktop.notify("Third", "The model is done.", "s4", {});
  await tick();
  listeners.get("notice-resize")({ sender: card.webContents }, 1);
  assert.deepEqual({ ...card.bounds }, { x: 2000 + 2560 - 384 - 6, y: -394, width: 384, height: 320 },
    "shown again, it comes to the screen the person is on");
  window.focused = false;
  const foreign = { sender: window.webContents, senderFrame: { url: "https://elsewhere.example/" } };
  const beforeUntrusted = { badges: badges.length, flashes: window.flashes.length, sent: sent.length };
  listeners.get("attention")(foreign);
  listeners.get("focus")(foreign);
  listeners.get("notify")(foreign, "Spoofed", "Ignored", "s9", {});
  await tick();
  assert.equal(badges.length, beforeUntrusted.badges, "untrusted IPC cannot update badges");
  assert.equal(window.flashes.length, beforeUntrusted.flashes, "untrusted IPC cannot flash the window");
  assert.equal(window.isFocused(), false, "untrusted IPC cannot focus the window");
  assert.equal(sent.length, beforeUntrusted.sent, "untrusted IPC cannot show a notice");

  window.focus();
  const before = sent.length;
  desktop.notify("In sight", "The model is done.", "s3", {});
  await tick();
  assert.equal(sent.length, before, "no notice while the app is in front");

window.emit("closed");
const finalBadges = badges.length, finalFlashes = window.flashes.length;
desktop.attention();
desktop.focus();
assert.equal(badges.length, finalBadges, "late IPC after closing the window must not create a badge");
assert.equal(window.flashes.length, finalFlashes);
console.log("ok");
})();
