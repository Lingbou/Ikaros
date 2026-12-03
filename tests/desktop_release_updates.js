const assert = require("node:assert/strict");
const { test } = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const crypto = require("node:crypto");
const { createRequire } = require("node:module");
const desktopRequire = createRequire(path.join(__dirname, "../desktop/package.json"));
const yaml = desktopRequire("js-yaml");
const { MacUpdater } = desktopRequire("electron-updater/out/MacUpdater");
const { parseUpdateInfo, resolveFiles, findFile } = desktopRequire("electron-updater/out/providers/Provider");
const { merge, publish, settings } = require("../desktop/scripts/release-updates");
const version = "0.2.0";
const options = { version, channel: "preview", macSigned: false, commit: "a".repeat(40) };
function fixture(t) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "freehand-updates-"));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const input = path.join(root, "input"), output = path.join(root, "output");
  const groups = [
    ["Freehand-macos-15", "latest-mac.yml", ["Freehand-0.2.0-arm64-mac.zip", "Freehand-0.2.0-arm64.dmg"]],
    ["Freehand-macos-15-intel", "latest-mac.yml", ["Freehand-0.2.0-mac.zip", "Freehand-0.2.0.dmg"]],
    ["Freehand-ubuntu-24.04", "latest-linux.yml",
      ["Freehand-0.2.0.AppImage", "freehand-desktop_0.2.0_amd64.deb", "freehand-desktop-0.2.0.x86_64.rpm"]],
  ];
  for (const [directory, manifest, names] of groups) {
    const dir = path.join(input, directory);
    fs.mkdirSync(dir, { recursive: true });
    const files = names.map((name) => {
      const content = Buffer.from(`Offline artifact ${name}`);
      fs.writeFileSync(path.join(dir, name), content);
      if (manifest === "latest-mac.yml") fs.writeFileSync(path.join(dir, `${name}.blockmap`), "blockmap");
      return { url: name, sha512: crypto.createHash("sha512").update(content).digest("base64"), size: content.length };
    });
    fs.writeFileSync(path.join(dir, manifest), yaml.dump({ version, files, releaseDate: "2026-12-03T00:00:00.000Z" }));
  }
  return { input, output, manifest: path.join(input, "Freehand-macos-15/latest-mac.yml") };
}

test("merged manifests select the correct Mac zip and Linux package in the real updater", async (t) => {
  const f = fixture(t);
  await merge(f.input, f.output, options);
  const base = new URL("https://github.com/microsoft/FreeHand/releases/download/v0.2.0/");
  const info = parseUpdateInfo(fs.readFileSync(path.join(f.output, "latest-mac.yml"), "utf8"));
  assert.equal(info.freehandMacSigned, false);
  assert.equal(info.freehandUpdateChannel, "preview");
  assert.equal(info.files.length, 4);
  assert.equal(info.path, "Freehand-0.2.0-mac.zip");
  const files = resolveFiles(info, base);
  for (const [arm, suffix] of [[true, "-arm64-mac.zip"], [false, "0.2.0-mac.zip"]]) {
    const selected = findFile(MacUpdater.filterFilesForArch(files, arm), "zip", ["dmg", "pkg"]);
    assert.ok(selected.url.pathname.endsWith(suffix));
  }
  const linux = parseUpdateInfo(fs.readFileSync(path.join(f.output, "latest-linux.yml"), "utf8"));
  assert.ok(findFile(resolveFiles(linux, base), "deb").url.pathname.endsWith("_amd64.deb"));
  assert.ok(findFile(resolveFiles(linux, base), "AppImage").url.pathname.endsWith(".AppImage"));
  assert.equal(linux.files.length, 3);
  assert.ok(findFile(resolveFiles(linux, base), "rpm").url.pathname.endsWith(".x86_64.rpm"));
  const checksums = fs.readFileSync(path.join(f.output, "SHA256SUMS-desktop.txt"), "utf8").trim().split("\n");
  assert.equal(checksums.length, 13);
  for (const line of checksums) {
    const [hash, name] = line.split("  ");
    assert.equal(hash, crypto.createHash("sha256").update(fs.readFileSync(path.join(f.output, name))).digest("hex"));
  }
});

for (const corruption of ["version", "sha512", "size", "missing-arch", "missing-deb", "missing-rpm", "missing-blockmap",
  "duplicate", "traversal", "url", "minimumSystemVersion"]) {
  test(`merging rejects ${corruption} before publishing`, async (t) => {
    const f = fixture(t), info = yaml.load(fs.readFileSync(f.manifest, "utf8"));
    if (corruption === "version") info.version = "0.1.0";
    if (corruption === "sha512") info.files[0].sha512 = "wrong";
    if (corruption === "size") info.files[0].size++;
    if (corruption === "duplicate") info.files[1] = info.files[0];
    if (corruption === "traversal") info.files[0].url = "../outside.zip";
    if (corruption === "url") info.files[0].url = "https://example.invalid/asset.zip";
    if (corruption === "minimumSystemVersion") info.minimumSystemVersion = "99.0.0";
    fs.writeFileSync(f.manifest, yaml.dump(info));
    if (corruption === "missing-arch") fs.rmSync(path.join(f.input, "Freehand-macos-15-intel"), { recursive: true });
    if (corruption === "missing-deb") {
      fs.unlinkSync(path.join(f.input, "Freehand-ubuntu-24.04/freehand-desktop_0.2.0_amd64.deb"));
    }
    if (corruption === "missing-rpm") {
      fs.unlinkSync(path.join(f.input, "Freehand-ubuntu-24.04/freehand-desktop-0.2.0.x86_64.rpm"));
    }
    if (corruption === "missing-blockmap") {
      fs.unlinkSync(path.join(f.input, "Freehand-macos-15/Freehand-0.2.0-arm64-mac.zip.blockmap"));
    }
    await assert.rejects(merge(f.input, f.output, options));
    assert.equal(fs.existsSync(f.output), false);
  });
}

test("stable releases require signed builds and stable SemVer", async (t) => {
  assert.throws(() => settings(version, "stable", false), /require signed/);
  assert.throws(() => settings("0.2.0-beta.1", "stable", true));
  assert.throws(() => settings(version, "unknown", true));
  assert.throws(() => settings(version, "preview", "true"));
  const f = fixture(t);
  await merge(f.input, f.output, { ...options, channel: "stable", macSigned: true });
  assert.equal(yaml.load(fs.readFileSync(path.join(f.output, "latest-mac.yml"), "utf8")).freehandMacSigned, true);
});

function github(releases = [], ref = null, annotated = null) {
  const calls = [];
  return { calls, run(command, args) {
    assert.equal(command, "gh"); calls.push(args);
    if (args.includes("--slurp")) return JSON.stringify([releases]);
    if (args[1]?.includes("matching-refs")) return JSON.stringify(ref ? [ref] : []);
    if (args[1]?.includes("/git/tags/")) return JSON.stringify({ object: annotated });
    assert.deepEqual(args.slice(0, 3), ["release", "create", "v0.2.0"]);
    return "draft created";
  } };
}

test("publishing creates exactly one preview draft for the selected commit", async (t) => {
  const f = fixture(t); await merge(f.input, f.output, options);
  const gh = github();
  publish(f.output, options, gh.run);
  const args = gh.calls.at(-1);
  assert.ok(args.includes("--draft")); assert.ok(args.includes("--prerelease"));
  assert.ok(args.includes(options.commit)); assert.ok(!args.includes("--clobber"));
  assert.equal(args.filter((arg) => arg.endsWith("latest-mac.yml")).length, 1);
  assert.equal(args.filter((arg) => arg.endsWith("freehand-desktop-0.2.0.x86_64.rpm")).length, 1);
});

for (const draft of [true, false]) {
  test(`existing releases are never overwritten (draft=${draft})`, (t) => {
    const f = fixture(t), gh = github([{ tag_name: "v0.2.0", draft }]);
    assert.throws(() => publish(f.output, options, gh.run), /already exists/);
    assert.equal(gh.calls.length, 1);
  });
}

test("a tag on another commit is refused, while a matching annotated tag is accepted", async (t) => {
  const f = fixture(t), stable = { ...options, channel: "stable", macSigned: true };
  await merge(f.input, f.output, stable);
  const ref = { ref: "refs/tags/v0.2.0", object: { type: "commit", sha: "b".repeat(40) } };
  assert.throws(() => publish(f.output, options, github([], ref).run), /another commit/);
  ref.object.type = "tag";
  const gh = github([], ref, { type: "commit", sha: options.commit });
  publish(f.output, stable, gh.run);
  assert.ok(!gh.calls.at(-1).includes("--prerelease"));
});

test("GitHub errors never fall through to release creation", (t) => {
  const f = fixture(t);
  assert.throws(() => publish(f.output, options, () => { throw new Error("offline"); }), /offline/);
});


test("publication rejects mismatched channel/signing metadata and unexpected files", async (t) => {
  const f = fixture(t); await merge(f.input, f.output, options);
  const gh = github();
  assert.throws(() => publish(f.output, { ...options, macSigned: true }, gh.run), /does not match/);
  assert.throws(() => publish(f.output, { ...options, macSigned: true, channel: "stable" }, gh.run), /does not match/);
  fs.writeFileSync(path.join(f.output, "unrelated.txt"), "not a release asset");
  assert.throws(() => publish(f.output, options, gh.run), /exactly the merged desktop assets/);
  assert.ok(gh.calls.every((args) => args[0] === "api"));
});
