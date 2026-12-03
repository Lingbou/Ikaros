// Build runners never publish: only this joined, verified artifact set can become a release draft.
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const { execFileSync } = require("node:child_process");
const yaml = require("js-yaml");
const semver = require("semver");
const REPO = "microsoft/FreeHand";

function settings(version, channel, macSigned) {
  if (semver.valid(version) !== version || !["preview", "stable"].includes(channel)
    || typeof macSigned !== "boolean") throw new Error("Invalid release settings");
  if (channel === "stable" && (!macSigned || semver.prerelease(version))) {
    throw new Error("Stable releases require signed macOS builds and a stable version");
  }
}

async function hashFile(file, algorithm, encoding) {
  const hash = crypto.createHash(algorithm);
  for await (const data of fs.createReadStream(file)) hash.update(data);
  return hash.digest(encoding);
}

function assets(version) {
  const mac = [`Freehand-${version}-mac.zip`, `Freehand-${version}-arm64-mac.zip`,
    `Freehand-${version}.dmg`, `Freehand-${version}-arm64.dmg`];
  const linux = [`Freehand-${version}.AppImage`, `freehand-desktop_${version}_amd64.deb`,
    `freehand-desktop-${version}.x86_64.rpm`];
  return { mac, linux };
}

async function merge(input, output, { version, channel, macSigned }) {
  settings(version, channel, macSigned);
  if (fs.existsSync(output)) throw new Error("Output directory must not already exist");
  const { mac, linux } = assets(version);
  const sources = [
    ["Freehand-macos-15-intel", "latest-mac.yml", [mac[0], mac[2]]],
    ["Freehand-macos-15", "latest-mac.yml", [mac[1], mac[3]]],
    ["Freehand-ubuntu-24.04", "latest-linux.yml", linux],
  ];
  const entries = new Map(), copies = new Map(), metadata = new Map();
  for (const [directory, manifest, expected] of sources) {
    const root = path.join(input, directory);
    const info = yaml.load(fs.readFileSync(path.join(root, manifest), "utf8"));
    if (info.version !== version || !Array.isArray(info.files) || info.files.length !== expected.length) {
      throw new Error(`Incomplete or wrong-version manifest: ${directory}`);
    }
    for (const file of info.files) {
      if (!expected.includes(file.url) || entries.has(file.url)) throw new Error("Unexpected or duplicate asset");
      const source = path.join(root, file.url);
      if (!fs.lstatSync(source).isFile()) throw new Error("Asset must be a regular file");
      const size = fs.statSync(source).size;
      if ((file.size !== undefined && file.size !== size)
        || file.sha512 !== await hashFile(source, "sha512", "base64")) throw new Error(`Invalid asset: ${file.url}`);
      entries.set(file.url, { ...file, size });
      copies.set(file.url, source);
      if (manifest === "latest-mac.yml") {
        const blockmap = `${source}.blockmap`;
        if (!fs.lstatSync(blockmap).isFile() || !fs.statSync(blockmap).size) throw new Error("Missing blockmap");
        copies.set(`${file.url}.blockmap`, blockmap);
      }
    }
    if (metadata.has(manifest)) {
      const previous = metadata.get(manifest);
      for (const key of ["minimumSystemVersion", "stagingPercentage"]) {
        if (previous[key] !== info[key]) throw new Error(`Conflicting ${key}`);
      }
    } else metadata.set(manifest, info);
  }
  fs.mkdirSync(output, { recursive: true });
  for (const [name, source] of copies) fs.copyFileSync(source, path.join(output, name));
  for (const [manifest, names] of [["latest-mac.yml", mac], ["latest-linux.yml", linux]]) {
    const original = metadata.get(manifest);
    const info = { version, files: names.map((name) => entries.get(name)), path: names[0],
      sha512: entries.get(names[0]).sha512, freehandUpdateChannel: channel,
      ...(manifest === "latest-mac.yml" ? { freehandMacSigned: macSigned } : {}) };
    for (const key of ["releaseDate", "releaseName", "releaseNotes", "minimumSystemVersion", "stagingPercentage"]) {
      if (original[key] !== undefined) info[key] = original[key];
    }
    fs.writeFileSync(path.join(output, manifest), yaml.dump(info, { lineWidth: 110 }));
  }
  const checksums = [];
  for (const name of fs.readdirSync(output).sort()) {
    checksums.push(`${await hashFile(path.join(output, name), "sha256", "hex")}  ${name}`);
  }
  fs.writeFileSync(path.join(output, "SHA256SUMS-desktop.txt"), checksums.join("\n") + "\n");
}

function publish(directory, { version, channel, macSigned, commit }, run = execFileSync) {
  settings(version, channel, macSigned);
  if (!/^[a-f0-9]{40}$/.test(commit)) throw new Error("A full release commit is required");
  const gh = (args) => run("gh", args, { encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
  const tag = `v${version}`;
  const releases = JSON.parse(gh(["api", "--paginate", "--slurp", `repos/${REPO}/releases?per_page=100`])).flat();
  // Refuse even a partially uploaded draft. A maintainer can remove that draft explicitly before retrying.
  if (releases.some((release) => release.tag_name === tag)) {
    throw new Error("Release already exists; nothing overwritten");
  }
  const refs = JSON.parse(gh(["api", `repos/${REPO}/git/matching-refs/tags/${tag}`]));
  const ref = refs.find((value) => value.ref === `refs/tags/${tag}`);
  if (ref) {
    let object = ref.object;
    for (let depth = 0; object.type === "tag" && depth < 5; depth++) {
      if (!/^[a-f0-9]{40}$/.test(object.sha)) throw new Error("Invalid tag object");
      object = JSON.parse(gh(["api", `repos/${REPO}/git/tags/${object.sha}`])).object;
    }
    if (object.type !== "commit" || object.sha !== commit) throw new Error("Existing tag points to another commit");
  }
  const { mac, linux } = assets(version);
  const expected = [...mac, ...linux, ...mac.map((name) => `${name}.blockmap`),
    "latest-mac.yml", "latest-linux.yml", "SHA256SUMS-desktop.txt"].sort();
  if (JSON.stringify(fs.readdirSync(directory).sort()) !== JSON.stringify(expected)) {
    throw new Error("Release directory must contain exactly the merged desktop assets");
  }
  for (const manifest of ["latest-mac.yml", "latest-linux.yml"]) {
    const info = yaml.load(fs.readFileSync(path.join(directory, manifest), "utf8"));
    if (info.version !== version || info.freehandUpdateChannel !== channel
      || (manifest === "latest-mac.yml" && info.freehandMacSigned !== macSigned)) {
      throw new Error("Release metadata does not match publishing settings");
    }
  }
  const files = expected.map((name) => path.join(directory, name));
  const notes = [`Desktop ${channel} build. Verify installation and upgrades on each target before publishing.`];
  if (!macSigned) {
    notes.push("macOS previews are ad-hoc signed, not notarized. Install manually; no in-place Mac updates.");
  }
  notes.push("Users of 0.1.0/0.1.1 must install a release containing the new updater manually once.");
  gh(["release", "create", tag, ...files, "--repo", REPO, "--draft", "--target", commit,
    "--title", `Freehand ${version}`, "--notes",
    notes.join("\n\n"),
    ...(channel === "preview" ? ["--prerelease"] : [])]);
}

if (require.main === module) {
  const [command, input, output, channel, signed, commit] = process.argv.slice(2);
  const options = { version: require("../package.json").version, channel, macSigned: signed === "true", commit };
  Promise.resolve().then(() => {
    if (!["true", "false"].includes(signed)) throw new Error("Specify whether macOS builds are signed");
    if (command === "merge") return merge(input, output, options);
    if (command === "publish") return publish(output, options);
    throw new Error("Expected merge or publish");
  }).catch((error) => { console.error(error.message); process.exitCode = 1; });
}
module.exports = { merge, publish, settings };
