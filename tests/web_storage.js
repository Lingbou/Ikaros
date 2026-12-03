"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const tick = () => new Promise((resolve) => setImmediate(resolve));

function browser() {
  const requests = [], reports = [], timers = new Map(), intervals = [], events = new Map();
  let count = 0;
  class Storage {
    constructor() { this.data = new Map(); }
    get length() { return this.data.size; }
    key(n) { return [...this.data.keys()][n]; }
    getItem(key) { return this.data.get(key) ?? null; }
    setItem(key, value) { this.data.set(key, String(value)); }
    removeItem(key) { this.data.delete(key); }
  }
  const localStorage = new Storage();
  const context = vm.createContext({
    Storage, localStorage, console, Blob, AbortController,
    crypto: { randomUUID: () => "test-window" },
    CustomEvent: class { constructor(type, data) { this.type = type; this.detail = data.detail; } },
    setTimeout(fn, ms) { const id = ++count; timers.set(id, { fn, ms }); return id; },
    clearTimeout(id) { timers.delete(id); },
    setInterval(fn) { intervals.push(fn); },
    addEventListener(type, fn) { events.set(type, fn); },
    dispatchEvent(event) { reports.push(event.detail); },
    document: { addEventListener() {} },
    fetch(url, options) {
      return new Promise((resolve, reject) => {
        requests.push({ url, options, body: JSON.parse(options.body), resolve, reject });
        options.signal.addEventListener("abort", () => reject(Object.assign(new Error(), { name: "AbortError" })));
      });
    },
  });
  context.window = context;
  vm.runInContext(fs.readFileSync(process.argv[3], "utf8"), context);
  return { context, localStorage, requests, reports, events, timers,
    retry: () => intervals.forEach((fn) => fn()),
    flush: (...args) => context.freehandStorage.flush(...args),
    ok: (n = requests.length - 1) => requests[n].resolve({ ok: true }),
    error: () => context.freehandStorage.error,
    put(key, value) { localStorage.setItem(key, JSON.stringify(value)); },
  };
}

const cases = {
  async unicode() {
    for (const leaving of [false, true]) {
      const b = browser();
      b.put("freehand.drafts", { chat: "草".repeat(30000) });
      const done = b.flush(leaving);
      const { options } = b.requests[0];
      assert.ok(options.body.length < 50000 && new Blob([options.body]).size > 65536);
      assert.equal(options.keepalive, false, "Unicode drafts must not repeatedly fail the keepalive byte limit");
      b.ok();
      assert.equal(await done, true);
      assert.equal(b.error(), "");
    }
  },
  async keepalive_only_when_leaving() {
    for (const leaving of [false, true]) {
      const b = browser();
      b.put("freehand.drafts", { chat: "draft" });
      const done = b.flush(leaving);
      assert.equal(b.requests[0].options.keepalive, leaving);
      b.ok();
      assert.equal(await done, true);
    }
  },
  async no_op() {
    const b = browser();
    b.put("freehand.drafts", {});
    assert.equal(await b.flush(), true);
    assert.equal(b.requests.length, 0, "empty draft saves must not create spurious sync failures");
    b.put("freehand.sideWidth", 300);
    const done = b.flush();
    b.ok();
    await done;
    b.put("freehand.sideWidth", 300);
    await b.flush();
    assert.equal(b.requests.length, 1);
  },
  async serialized_events() {
    const b = browser();
    b.put("freehand.drafts", { chat: "first" });
    const first = b.flush();
    b.put("freehand.drafts", { chat: "latest" });
    b.events.get("online")({ type: "online" });
    b.events.get("online")({ type: "online" });
    assert.equal(b.requests.length, 1, "online events must not bypass an in-flight save");
    b.ok();
    await first;
    await tick();
    assert.equal(b.requests.length, 2);
    assert.equal(b.requests[1].body.changes["freehand.drafts"].chat, "latest");
    b.ok();
    await tick();
    assert.equal(b.error(), "");
    assert.equal(b.requests.length, 2);
  },
  async leaving_supersedes() {
    for (const newestFails of [false, true]) {
      const b = browser();
      b.put("freehand.drafts", { a: "first", b: "unchanged" });
      const first = b.flush();
      b.put("freehand.drafts", { a: "latest", b: "unchanged" });
      const leaving = b.flush(true);
      assert.equal(b.requests.length, 2, "unloading cannot wait for an unprotected request");
      assert.deepEqual(b.requests[1].body.changes["freehand.drafts"], { a: "latest", b: "unchanged" });
      assert.ok(b.requests[1].body.seq > b.requests[0].body.seq);
      if (newestFails) b.requests[1].reject(new Error("New request failed")); else b.ok(1);
      assert.equal(await leaving, !newestFails);
      if (newestFails) b.ok(0); else b.requests[0].reject(new Error("Old request failed"));
      await first;
      assert.equal(Boolean(b.error()), newestFails, "an obsolete result must not change the save warning");
      const retry = b.flush();
      if (newestFails) {
        assert.equal(b.requests.length, 3);
        assert.equal(b.requests[2].body.changes["freehand.drafts"].a, "latest");
        b.ok(2);
      } else assert.equal(b.requests.length, 2, "an obsolete failure must not requeue an older draft");
      assert.equal(await retry, true);
      assert.equal(b.error(), "");
    }
  },
  async retry_latest() {
    const b = browser();
    b.put("freehand.drafts", { a: "old", b: "remove me" });
    b.put("freehand.lastSession", "old");
    const done = b.flush();
    b.put("freehand.drafts", { a: "new", c: "new chat" });
    b.localStorage.removeItem("freehand.lastSession");
    b.requests[0].reject(new Error("Failed to fetch"));
    assert.equal(await done, false);
    assert.match(b.error(), /Retrying automatically/);
    b.retry();
    assert.deepEqual(b.requests[1].body.changes, {
      "freehand.drafts": { a: "new", b: null, c: "new chat" }, "freehand.lastSession": null,
    });
    b.ok();
    await tick();
    assert.equal(b.error(), "");
    assert.equal(b.reports.at(-1), "", "recovery must dismiss the warning");
  },
  async timeout() {
    const b = browser();
    b.put("freehand.drafts", { chat: "keep this" });
    const done = b.flush();
    const timeout = [...b.timers.values()].find((timer) => timer.ms === 15000);
    assert.ok(timeout, "a stalled service must not trap every later save behind the same request");
    timeout.fn();
    assert.equal(await done, false);
    assert.match(b.error(), /did not respond/);
    b.retry();
    assert.equal(b.requests[1].body.changes["freehand.drafts"].chat, "keep this");
    b.ok();
    await tick();
    assert.equal(b.error(), "");
  },
};
cases[process.argv[2]]().then(() => console.log("ok"))
  .catch((err) => { console.error(err); process.exitCode = 1; });
