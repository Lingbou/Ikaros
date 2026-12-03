"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const vm = require("node:vm");
const { install } = require("../desktop/development");
const root = fs.mkdtempSync(path.join(os.tmpdir(), "freehand-ui-source-"));

async function check() {
  fs.writeFileSync(path.join(root, "index.html"), "current page");
  fs.writeFileSync(path.join(root, "app.js"), "current script");
  fs.writeFileSync(path.join(root, "private.json"), "not a UI asset");
  fs.writeFileSync(path.join(root, "splash.js"), "new script");
  let handler, registrations = 0, forwarded, upstream;
  const session = {
    protocol: { handle(scheme, fn) { assert.equal(scheme, "http"); handler = fn; registrations++; } },
    async fetch(request, options) {
      assert.equal(options.bypassCustomProtocolHandlers, true);
      forwarded = request;
      return upstream;
    },
  };
  const origin = "http://127.0.0.1:8123";
  const request = (route, options) => new Request(origin + route, options);
  const old = () => new Response("old UI", { headers: { "content-length": "6", etag: "old",
    "content-security-policy": "default-src 'self'", "x-content-type-options": "nosniff" } });
  install(session, root, () => origin);
  install(session, root, () => origin);
  assert.equal(registrations, 1);
  upstream = old();
  const page = await handler(request("/"));
  assert.equal(await page.text(), "current page");
  assert.equal(page.headers.get("content-security-policy"), "default-src 'self'");
  assert.equal(page.headers.get("cache-control"), "no-store");
  assert.equal(page.headers.get("content-type"), "text/html; charset=utf-8");
  assert.equal(page.headers.get("content-length"), null);
  assert.equal(page.headers.get("etag"), null);
  upstream = new Response('<!doctype html>\n<html lang="en" data-theme="dark">\nold page');
  fs.writeFileSync(path.join(root, "index.html"), '<!doctype html>\n<html lang="en">\ncurrent page');
  assert.equal(await (await handler(request("/"))).text(),
    '<!doctype html>\n<html data-theme="dark" lang="en">\ncurrent page', "the chosen theme is kept");
  fs.writeFileSync(path.join(root, "app.js"), "edited after launch");
  upstream = old();
  assert.equal(await (await handler(request("/app.js"))).text(), "edited after launch");

  for (const status of [303, 401, 403, 404, 503]) {
    upstream = new Response("service response", { status, headers: { location: "/" } });
    assert.equal(await handler(request("/")), upstream, `keep service status ${status}`);
  }
  // a file added to the UI after the service started: the old service does not know it
  upstream = new Response("not found", { status: 404, headers: { "content-type": "text/plain" } });
  const added = await handler(request("/splash.js"));
  assert.equal(added.status, 200);
  assert.equal(await added.text(), "new script");
  assert.equal(added.headers.get("content-type"), "text/javascript; charset=utf-8");
  upstream = new Response("not found", { status: 404 });
  assert.equal(await handler(request("/missing.js")), upstream);
  upstream = new Response("sign in", { status: 403 });
  assert.equal(await handler(request("/splash.js")), upstream, "a refused sign-in is never bypassed");
  upstream = old();
  const redirect = await handler(request("/?token=test-only"));
  assert.equal(redirect.status, 303);
  assert.equal(redirect.headers.get("location"), origin + "/");
  upstream = old();
  assert.equal(await handler(request("/private.json")), upstream);
  assert.equal(await handler(new Request("http://localhost:9000/app.js")), upstream);
  const post = request("/api/workbench/state", { method: "POST", body: '{"changes":{}}' });
  assert.equal(await handler(post), upstream);
  assert.equal(forwarded, post);
  assert.equal(await forwarded.text(), '{"changes":{}}');
  const stream = new ReadableStream({ start(controller) { controller.enqueue(new TextEncoder().encode("data: hi\n"));
    controller.close(); } });
  upstream = new Response(stream, { headers: { "content-type": "text/event-stream" } });
  assert.equal(await handler(request("/api/sessions/test/events")), upstream);
  assert.equal(await upstream.text(), "data: hi\n");

  const main = fs.readFileSync(path.join(__dirname, "..", "desktop", "main.js"), "utf8");
  const accessible = new Set(["/repo/.venv/bin/freehand", "/resources/freehand/freehand", "/installed/freehand"]);
  const context = vm.createContext({ __dirname: "/repo/desktop", path, os, app: { isPackaged: false },
    process: { env: { PATH: "/installed" }, platform: "darwin", resourcesPath: "/resources" },
    fs: { constants: { X_OK: 1 }, accessSync(file) { if (!accessible.has(file)) throw new Error("missing"); } },
    readState: () => ({}),
  });
  vm.runInContext(main.slice(main.indexOf("function findFreehand()"), main.indexOf("const statePath =")), context);
  const cli = () => vm.runInContext("findFreehand()", context);
  assert.equal(cli(), "/repo/.venv/bin/freehand");
  context.process.env.FREEHAND_BIN = "/explicit/freehand";
  assert.equal(cli(), "/explicit/freehand");
  delete context.process.env.FREEHAND_BIN;
  context.app.isPackaged = true;
  assert.equal(cli(), "/resources/freehand/freehand");
  context.app.isPackaged = false;
  accessible.delete("/repo/.venv/bin/freehand");
  accessible.delete("/resources/freehand/freehand");
  assert.equal(cli(), "/installed/freehand");

  let setShortcuts, remembered;
  const shortcuts = vm.createContext({ trusted: () => true, buildMenu() {},
    remember(value) { remembered = value; }, ipcMain: { handle(name, handler) {
      assert.equal(name, "set-shortcuts"); setShortcuts = handler;
    } },
  });
  vm.runInContext(main.slice(main.indexOf('ipcMain.handle("set-shortcuts"')), shortcuts);
  setShortcuts({}, { new: "Mod+N", panel: "Mod+Alt+B" });
  assert.equal(remembered.shortcuts.panel, "Mod+Alt+B");
  assert.throws(() => setShortcuts({}, { panel: "Mod+Q" }), /conflicting/);
}

check().then(() => console.log("ok")).catch((error) => { console.error(error); process.exitCode = 1; })
  .finally(() => fs.rmSync(root, { recursive: true, force: true }));
