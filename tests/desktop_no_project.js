// Exercise the real Electron folder persistence and preload bridge without launching Electron or a model.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.join(__dirname, "..", "desktop");
const main = fs.readFileSync(path.join(root, "main.js"), "utf8");
let saved = {};
const handlers = {}, listeners = {};
const trustedEvent = { trusted: true };
const trusted = (event) => Boolean(event && event.trusted);
const assertTrusted = (event) => { if (!trusted(event)) throw new Error("Untrusted window"); };
const context = vm.createContext({
  fs: { statSync: (folder) => ({ isDirectory: () => folder === "/project" }) },
  os: { homedir: () => "/home" }, readState: () => saved,
  remember: (changes) => { saved = { ...saved, ...changes }; },
  ipcMain: { handle: (name, fn) => { handlers[name] = fn; }, on: (name, fn) => { listeners[name] = fn; } },
  pickFolder: () => "/project", trusted, assertTrusted,
});
vm.runInContext(main.slice(main.indexOf("const isFolder ="), main.indexOf("// Resolves to the page's address")),
                context);
vm.runInContext(main.split("\n").filter((line) => line.startsWith("ipcMain.") && line.includes("folder")).join("\n"),
                context);
const cwd = () => vm.runInContext("lastFolder()", context);
assert.throws(() => handlers["last-folder"]({}), /Untrusted/);
assert.throws(() => handlers["pick-folder"]({}), /Untrusted/);
assert.equal(handlers["last-folder"](trustedEvent), null);
assert.equal(cwd(), "/home", "the server still needs a real launch cwd, not the selected project");
listeners.folder({}, "/project");
assert.equal(saved.folder, undefined, "untrusted IPC cannot overwrite the remembered folder");
listeners.folder(trustedEvent, "/project");
assert.equal(handlers["last-folder"](trustedEvent), "/project");
assert.equal(cwd(), "/project");
listeners.folder(trustedEvent, "/gone");
assert.equal(saved.folder, "/project", "an invalid folder cannot replace the last selection");

let desktop;
vm.runInNewContext(fs.readFileSync(path.join(root, "preload.js"), "utf8"), {
  process: { platform: "darwin" },
  require: (name) => {
    assert.equal(name, "electron");
    return {
      contextBridge: { exposeInMainWorld: (_, value) => { desktop = value; } }, webUtils: {},
      ipcRenderer: {
        send: (name, value) => listeners[name](trustedEvent, value),
        invoke: async (name) => handlers[name](trustedEvent),
      },
    };
  },
});
(async () => {
  assert.equal(await desktop.lastFolder(), "/project");
  desktop.rememberFolder(null);
  assert.equal(saved.folder, null, "No project must survive IPC as null, not the string 'null'");
  assert.equal(await desktop.lastFolder(), null);
  assert.equal(cwd(), "/home");
  desktop.rememberFolder("/project");
  assert.equal(await desktop.lastFolder(), "/project");
  saved = { folder: "/gone" };
  assert.equal(await desktop.lastFolder(), null);
  console.log("ok");
})().catch((err) => { console.error(err); process.exitCode = 1; });
