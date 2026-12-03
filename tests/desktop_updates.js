const assert = require("node:assert/strict");
const { test } = require("node:test");
const { EventEmitter } = require("node:events");
const { createUpdates, publishedReleases, latestRelease, installerURL, prepareMacInstall }
  = require("../desktop/updates");
const base = "https://github.com/microsoft/FreeHand/releases";
function release(version = "0.2.0", changes = {}) {
  const names = [`Freehand-${version}-arm64.dmg`, `Freehand-${version}.dmg`, `Freehand-${version}.AppImage`,
    `freehand-desktop_${version}_amd64.deb`, `freehand-desktop-${version}.x86_64.rpm`];
  return { tag_name: `v${version}`, draft: false, prerelease: true,
    assets: names.map((name) => ({ name, browser_download_url: `${base}/download/v${version}/${name}` })), ...changes };
}
function fixture(options = {}) {
  const calls = [], answers = [], engine = new EventEmitter();
  Object.defineProperty(engine, "channel", {
    get() { return this.selectedChannel; },
    set(value) { this.selectedChannel = value; this.allowDowngrade = true; },
  });
  engine.setFeedURL = (feed) => calls.push(["feed", feed]);
  engine.checkForUpdates = async () => {
    calls.push(["check"]);
    return { updateInfo: { version: "0.2.0", freehandMacSigned: true,
      files: ["Freehand-0.2.0-arm64-mac.zip", "Freehand-0.2.0-mac.zip", "Freehand-0.2.0.AppImage",
        "freehand-desktop_0.2.0_amd64.deb"].map((url) => ({ url, sha512: "fixture-hash" })) } };
  };
  engine.downloadUpdate = async () => { calls.push(["download"]); };
  engine.quitAndInstall = (...args) => { calls.push(["quit", ...args]); };
  const config = { currentVersion: "0.1.1", channel: "preview", platform: "darwin", arch: "arm64", macSigned: true,
    getUpdater: () => { calls.push(["updater"]); return engine; },
    releases: async (channel) => { calls.push(["releases", channel]); return [release()]; },
    showDialog: async (dialog) => { calls.push(["dialog", dialog]); return { response: answers.shift() ?? 1 }; },
    openExternal: async (url) => { calls.push(["open", url]); },
    callService: async (route) => { calls.push([route]); return { busy: false }; },
    prepareInstall: async () => { calls.push(["verify"]); },
    recoverService: async () => { calls.push(["recover"]); },
    saveDrafts: async () => { calls.push(["save"]); }, ...options };
  return { calls, answers, engine, config, check: createUpdates(config),
    count: (name) => calls.filter((entry) => entry[0] === name).length };
}

test("preview discovers numeric GitHub prereleases; stable excludes previews and drafts; never downgrade", () => {
  const versions = [release("0.10.0"), release("0.9.0"), release("2.0.0", { draft: true }),
    release("0.8.0", { prerelease: false }), release("3.0.0-beta.1", { prerelease: false }),
    release("0.3.0", { tag_name: "other-tag" })];
  assert.equal(latestRelease(versions, "0.1.1", "preview").tag_name, "v3.0.0-beta.1");
  assert.equal(latestRelease(versions.slice(0, 4), "0.1.1", "preview").tag_name, "v0.10.0");
  assert.equal(latestRelease(versions, "0.1.1", "stable").tag_name, "v0.8.0");
  assert.equal(latestRelease([release("0.1.1"), release("0.1.0")], "0.1.1", "preview"), null);
  assert.throws(() => latestRelease([], "invalid", "stable"));
  assert.throws(() => latestRelease([], "0.1.1", "unknown"));
});

test("release requests are bounded and unauthenticated, with stable-only 404 handling", async () => {
  const request = async (url, options) => {
    assert.equal(url, "https://api.github.com/repos/microsoft/FreeHand/releases?per_page=100");
    assert.ok(options.signal instanceof AbortSignal);
    assert.equal(options.headers.Authorization, undefined);
    return { ok: true, json: async () => [release()] };
  };
  assert.equal((await publishedReleases("preview", request))[0].tag_name, "v0.2.0");
  assert.deepEqual(await publishedReleases("stable", async (url) => {
    assert.ok(url.endsWith("/latest")); return { status: 404 };
  }), []);
  for (const status of [403, 429, 500]) {
    await assert.rejects(publishedReleases("preview", async () => ({ status })), /discovery failed/);
  }
  await assert.rejects(publishedReleases("preview", async () => ({ ok: true, json: async () => ({}) })));
  await assert.rejects(publishedReleases("stable", async () => { throw new Error("offline"); }), /offline/);
});

test("manual links select the exact architecture and package, never arbitrary asset URLs", () => {
  assert.ok(installerURL(release(), "darwin", "arm64").endsWith("-arm64.dmg"));
  assert.ok(installerURL(release(), "darwin", "x64").endsWith("0.2.0.dmg"));
  assert.ok(installerURL(release(), "linux", "x64", "deb").endsWith("_amd64.deb"));
  assert.ok(installerURL(release(), "linux", "x64", "AppImage").endsWith(".AppImage"));
  assert.ok(installerURL(release(), "linux", "x64", "rpm").endsWith(".x86_64.rpm"));
  assert.equal(installerURL(release(), "linux", "arm64"), null);
  const malicious = release();
  malicious.assets.forEach((asset) => { asset.browser_download_url = "https://example.invalid/installer"; });
  assert.equal(installerURL(malicious, "darwin", "arm64"), null);
});

test("unsigned Mac uses the matching manual installer, without loading the native updater", async () => {
  const f = fixture({ macSigned: false }); f.answers.push(0);
  assert.match((await f.check()).message, /Opened the official download/);
  assert.equal(f.count("updater"), 0);
  assert.equal(f.calls.find(([name]) => name === "open")[1], `${base}/download/v0.2.0/Freehand-0.2.0-arm64.dmg`);
});

test("unsupported and missing packages offer the official release page instead of another architecture", async () => {
  const f = fixture({ platform: "linux", arch: "arm64" }); f.answers.push(0);
  await f.check();
  assert.equal(f.calls.find(([name]) => name === "open")[1], `${base}/tag/v0.2.0`);
  assert.equal(f.count("updater"), 0);
});

test("download Later retains the update; the next check installs without network or a second download", async () => {
  const f = fixture(); f.answers.push(0, 1, 0);
  assert.match((await f.check()).message, /Update downloaded/);
  assert.equal(f.count("quit"), 0);
  assert.match((await f.check()).message, /Restarting/);
  for (const name of ["releases", "updater", "check", "download", "quit"]) assert.equal(f.count(name), 1, name);
  assert.deepEqual(f.calls.filter(([name]) => ["/api/ping", "verify", "save", "/api/shutdown", "quit"].includes(name)),
    [["/api/ping"], ["verify"], ["save"], ["/api/shutdown"], ["quit", false, true]]);
  assert.equal(f.engine.autoDownload, false);
  assert.equal(f.engine.autoInstallOnAppQuit, false);
  assert.equal(f.engine.allowPrerelease, true);
  assert.equal(f.engine.allowDowngrade, false);
  assert.equal(f.engine.channel, "latest");
  assert.equal(f.engine.listenerCount("error"), 1);
  assert.equal(f.calls.find(([name]) => name === "feed")[1].url, `${base}/download/v0.2.0/`);
});

test("Download Later does not download and can be retried", async () => {
  const f = fixture();
  assert.match((await f.check()).message, /postponed/);
  assert.equal(f.count("download"), 0);
  f.answers.push(0, 1);
  await f.check();
  assert.equal(f.count("download"), 1);
  assert.equal(f.engine.listenerCount("error"), 1);
});

test("busy and unknown service state block installation but keep the downloaded update", async () => {
  for (const health of [{ busy: true }, {}]) {
    let state = health;
    const f = fixture({ callService: async () => state }); f.answers.push(0, 0, 0);
    assert.match((await f.check()).message, /Finish running tasks/);
    assert.equal(f.count("save"), 0); assert.equal(f.count("quit"), 0);
    state = { busy: false };
    await f.check();
    assert.equal(f.count("download"), 1); assert.equal(f.count("quit"), 1);
  }
});

for (const failing of ["/api/ping", "save", "/api/shutdown"]) {
  test(`${failing} failure never quits or loses the downloaded update`, async () => {
    let fail = true;
    const invoke = async (step) => {
      if (fail && failing === step) throw new Error("not ready");
      return { busy: false };
    };
    const f = fixture({ saveDrafts: () => invoke("save"), callService: invoke }); f.answers.push(0, 0, 0);
    assert.match((await f.check()).message, /Installation could not start/);
    assert.equal(f.count("quit"), 0);
    fail = false;
    await f.check();
    assert.equal(f.count("quit"), 1); assert.equal(f.count("download"), 1);
  });
}

test("concurrent checks share one operation and do not duplicate dialogs", async () => {
  let resolve;
  const f = fixture({ releases: () => new Promise((done) => { resolve = done; }) });
  const a = f.check(), b = f.check();
  assert.equal(a, b);
  resolve([release()]);
  await Promise.all([a, b]);
  assert.equal(f.count("dialog"), 1);
});

for (const eventError of [false, true]) {
  test(`failed downloads are retryable, including asynchronous errors (${eventError})`, async () => {
    const f = fixture(); f.answers.push(0, 1);
    f.engine.downloadUpdate = async () => {
      if (eventError) f.engine.emit("error", new Error("signature or checksum"));
      else throw new Error("offline");
    };
    await f.check();
    assert.equal(f.count("quit"), 0);
    assert.match(f.calls.filter(([name]) => name === "dialog").at(-1)[1].detail, /Automatic update failed/);
    f.engine.downloadUpdate = async () => {};
    f.answers.push(0, 0);
    await f.check();
    assert.equal(f.count("quit"), 1);
    assert.equal(f.engine.listenerCount("error"), 1);
  });
}

test("a signed client refuses automatic installation of an unsigned target or mismatched metadata", async () => {
  for (const info of [{ version: "0.2.0", freehandMacSigned: false }, { version: "0.1.0" }, null]) {
    const f = fixture();
    f.engine.checkForUpdates = async () => info && { updateInfo: info };
    await f.check();
    assert.equal(f.count("download"), 0); assert.equal(f.count("quit"), 0);
    assert.match(f.calls.find(([name]) => name === "dialog")[1].buttons[0], /download/);
  }
});

test("Linux AppImage and deb use native updates; stable clients opt out of prereleases", async () => {
  for (const packageType of ["AppImage", "deb"]) {
    const f = fixture({ platform: "linux", arch: "x64", packageType, channel: "stable",
      releases: async () => [release("0.2.0", { prerelease: false })] });
    f.answers.push(0, 0);
    await f.check();
    assert.equal(f.count("quit"), 1); assert.equal(f.engine.allowPrerelease, false);
  }
});

test("offline discovery is not reported as up to date; a later check can retry", async () => {
  let offline = true;
  const f = fixture({ releases: async () => { if (offline) throw new Error("network"); return []; } });
  assert.match((await f.check()).message, /check failed/);
  offline = false;
  assert.match((await f.check()).message, /up to date/);
  assert.equal(f.count("updater"), 0);
});


test("Mac native signature validation completes before service shutdown, and removes its listeners", async () => {
  for (const outcome of ["success", "error", "throw", "timeout"]) {
    const native = new EventEmitter();
    native.checkForUpdates = () => {
      if (outcome === "throw") throw new Error("signature");
      if (outcome === "success") native.emit("update-downloaded");
      if (outcome === "error") native.emit("error", new Error("signature"));
    };
    const staged = prepareMacInstall(native, 5);
    if (outcome === "success") await staged;
    else await assert.rejects(staged, /signature|timed out/);
    assert.equal(native.listenerCount("error"), 0);
    assert.equal(native.listenerCount("update-downloaded"), 0);
  }
});

test("native signature failure never shuts down the service", async () => {
  const f = fixture({ prepareInstall: async () => {
    f.engine.emit("error", new Error("signature mismatch"));
    throw new Error("signature mismatch");
  } });
  f.answers.push(0, 0, 1);
  await f.check();
  assert.equal(f.count("/api/shutdown"), 0);
  assert.equal(f.count("save"), 0);
  assert.equal(f.count("quit"), 0);
  assert.match(f.calls.filter(([name]) => name === "dialog").at(-1)[1].detail, /verification or installation failed/);
});

test("installer rejection after shutdown restores the service and offers a manual download", async () => {
  const f = fixture({ platform: "linux", arch: "x64", packageType: "deb" }); f.answers.push(0, 0, 1);
  f.engine.quitAndInstall = () => f.engine.emit("error", new Error("package manager refused"));
  await f.check();
  assert.equal(f.count("/api/shutdown"), 1);
  assert.equal(f.count("recover"), 1);
});


test("an incomplete feed never silently falls back from Apple Silicon to Intel", async () => {
  const f = fixture();
  f.engine.checkForUpdates = async () => ({ updateInfo: { version: "0.2.0", freehandMacSigned: true,
    files: [{ url: "Freehand-0.2.0-mac.zip", sha512: "fixture-hash" }] } });
  await f.check();
  assert.equal(f.count("download"), 0);
  assert.match(f.calls.find(([name]) => name === "dialog")[1].detail, /Automatic update failed/);
});


test("RPM updates offer a manual RPM download, never native installation or another package format", async () => {
  for (const missing of [false, true]) {
    const published = release();
    if (missing) published.assets = published.assets.filter((asset) => !asset.name.endsWith(".rpm"));
    const f = fixture({ platform: "linux", arch: "x64", packageType: "rpm", releases: async () => [published] });
    f.answers.push(0);
    await f.check();
    assert.equal(f.count("updater"), 0);
    assert.equal(f.count("quit"), 0);
    assert.equal(f.calls.find(([name]) => name === "open")[1], missing ? `${base}/tag/v0.2.0`
      : `${base}/download/v0.2.0/freehand-desktop-0.2.0.x86_64.rpm`);
  }
});
