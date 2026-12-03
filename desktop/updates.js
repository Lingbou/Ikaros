// Release discovery is separate from installation: preview releases need not have a prerelease SemVer suffix.
const semver = require("semver");
const RELEASES = "https://github.com/microsoft/FreeHand/releases";
const API = "https://api.github.com/repos/microsoft/FreeHand/releases";

async function publishedReleases(channel, request = fetch) {
  if (!["preview", "stable"].includes(channel)) throw new Error("Invalid update channel");
  const response = await request(channel === "stable" ? `${API}/latest` : `${API}?per_page=100`, {
    headers: { Accept: "application/vnd.github+json", "User-Agent": "Freehand-desktop" },
    signal: AbortSignal.timeout(20000),
  });
  if (response.status === 404 && channel === "stable") return [];
  if (!response.ok) throw new Error("Release discovery failed");
  const data = await response.json();
  if (channel === "stable") return [data];
  if (!Array.isArray(data)) throw new Error("Invalid release response");
  return data;
}

function latestRelease(releases, current, channel) {
  if (!semver.valid(current) || !["preview", "stable"].includes(channel)) throw new Error("Invalid update settings");
  return releases.filter((release) => {
    const version = typeof release.tag_name === "string" ? release.tag_name.slice(1) : "";
    return !release.draft && release.tag_name === `v${version}` && semver.valid(version) === version
      && (channel === "preview" || (!release.prerelease && !semver.prerelease(version)))
      && semver.gt(version, current);
  }).sort((a, b) => semver.rcompare(a.tag_name.slice(1), b.tag_name.slice(1)))[0] || null;
}

function installerNames(version, platform, arch, packageType) {
  if (platform === "darwin" && arch === "arm64") return [`Freehand-${version}-arm64.dmg`];
  if (platform === "darwin" && arch === "x64") return [`Freehand-${version}.dmg`];
  if (platform === "linux" && arch === "x64") {
    if (packageType === "deb") return [`freehand-desktop_${version}_amd64.deb`];
    if (packageType === "rpm") return [`freehand-desktop-${version}.x86_64.rpm`];
    return [`Freehand-${version}.AppImage`];
  }
  return [];
}

function installerURL(release, platform, arch, packageType) {
  const names = installerNames(release.tag_name.slice(1), platform, arch, packageType);
  for (const name of names) {
    const url = `${RELEASES}/download/${release.tag_name}/${encodeURIComponent(name)}`;
    if (release.assets?.some((asset) => asset.name === name && asset.browser_download_url === url)) return url;
  }
  return null;
}

// With autoInstallOnAppQuit=false, downloading the ZIP does not yet ask Squirrel to validate/stage it.
// Wait for the native confirmation before stopping the local service, without enabling install-on-quit.
function prepareMacInstall(nativeUpdater, timeoutMs = 120000) {
  return new Promise((resolve, reject) => {
    const finish = (error) => {
      clearTimeout(timer);
      nativeUpdater.removeListener("update-downloaded", done);
      nativeUpdater.removeListener("error", fail);
      if (error) reject(error); else resolve();
    };
    const done = () => finish(), fail = (error) => finish(error);
    const timer = setTimeout(() => fail(new Error("Native update validation timed out")), timeoutMs);
    nativeUpdater.once("update-downloaded", done);
    nativeUpdater.once("error", fail);
    try { nativeUpdater.checkForUpdates(); } catch (error) { fail(error); }
  });
}

function createUpdates({ currentVersion, channel, platform, arch, packageType, macSigned,
  getUpdater, showDialog, openExternal, callService, saveDrafts, prepareInstall, recoverService,
  releases = publishedReleases }) {
  let pending = null, ready = null, autoUpdater = null, failed = false, prepared = false;

  function updater() {
    if (!autoUpdater) {
      autoUpdater = getUpdater();
      autoUpdater.logger = null;
      autoUpdater.autoDownload = false;
      autoUpdater.autoInstallOnAppQuit = false;
      autoUpdater.allowPrerelease = channel === "preview";
      autoUpdater.channel = "latest";
      // Setting channel enables downgrades in electron-updater, so override it afterwards.
      autoUpdater.allowDowngrade = false;
      autoUpdater.on("error", () => { failed = true; ready = null; });
    }
    return autoUpdater;
  }

  async function manual(release, reason) {
    const url = installerURL(release, platform, arch, packageType);
    const answer = await showDialog({ type: "info", message: `Freehand ${release.tag_name.slice(1)} is available`,
      detail: `${reason}\n${url ? "Download the installer for this computer, then install it manually."
        : "No matching installer was found. Open the release page to review supported platforms."}`,
      buttons: [url ? "Open installer download" : "Open release page", "Later"], cancelId: 1 });
    if (answer.response !== 0) return { message: "Update postponed." };
    await openExternal(url || `${RELEASES}/tag/${release.tag_name}`);
    return { message: "Opened the official download. Finish tasks and close Freehand before replacing the app." };
  }

  async function install() {
    const release = ready;
    let stopped = false;
    const answer = await showDialog({ type: "info", message: `Freehand ${ready.tag_name.slice(1)} is ready`,
      detail: "Installation waits until tasks and integrated terminals are finished.",
      buttons: ["Restart and install", "Later"], cancelId: 1 });
    if (answer.response !== 0) return { message: "Update downloaded. Check for updates again when ready to install." };
    try {
      const health = await callService("/api/ping");
      if (health.busy !== false) {
        return { message: "Finish running tasks and close integrated terminals before installing." };
      }
      if (platform === "darwin" && !prepared) {
        await prepareInstall();
        prepared = true;
      }
      if (failed || !ready) throw new Error("Update is no longer ready");
      await saveDrafts();
      await callService("/api/shutdown", {});
      stopped = true;
      updater().quitAndInstall(false, true);
      if (failed) throw new Error("Installer refused the update");
      return { message: "Restarting to install the update." };
    } catch {
      if (stopped) {
        try { await recoverService(); } catch { /* the existing Service Health panel offers recovery */ }
      }
      if (!ready) return manual(release,
        "Update verification or installation failed. No automatic update was installed.");
      return { message: "Installation could not start. Your update is kept; check Service Health and try again." };
    }
  }

  async function check() {
    if (ready) return install();
    const release = latestRelease(await releases(channel), currentVersion, channel);
    if (!release) return { message: `You're up to date on the ${channel} channel.` };
    if ((platform === "darwin" && !macSigned) || (platform === "linux" && !["AppImage", "deb"].includes(packageType))
      || !installerNames(release.tag_name.slice(1), platform, arch, packageType).length) {
      return manual(release, platform === "darwin"
        ? "This Mac build cannot install updates in place: a Developer ID signature is required."
        : "This package cannot install updates in place.");
    }
    try {
      failed = false;
      const engine = updater();
      // Pin the metadata and downloads to the selected release, not GitHub's stable-only /latest redirect.
      engine.setFeedURL({ provider: "generic", url: `${RELEASES}/download/${release.tag_name}/`,
        channel: "latest", useMultipleRangeRequest: false });
      const found = await engine.checkForUpdates();
      if (!found || found.updateInfo.version !== release.tag_name.slice(1)) throw new Error("Missing update metadata");
      if (platform === "darwin" && found.updateInfo.freehandMacSigned !== true) {
        return manual(release, "This release is not marked Developer ID signed; automatic installation is disabled.");
      }
      const version = release.tag_name.slice(1);
      const expected = platform === "darwin"
        ? `Freehand-${version}${arch === "arm64" ? "-arm64" : ""}-mac.zip`
        : installerNames(version, platform, arch, packageType)[0];
      // MacUpdater otherwise permits an Intel fallback when a broken feed omits the Apple Silicon ZIP.
      if (!found.updateInfo.files?.some((file) => file.url === expected && typeof file.sha512 === "string")) {
        throw new Error("Missing update for this architecture and package");
      }
      if (found.isUpdateAvailable === false) {
        return manual(release, "This update cannot be installed automatically on this system.");
      }
      const answer = await showDialog({ type: "info", message: `Freehand ${found.updateInfo.version} is available`,
        detail: "Download the update? You will be asked again before restarting to install.",
        buttons: ["Download", "Later"], cancelId: 1 });
      if (answer.response !== 0) return { message: "Update postponed." };
      await engine.downloadUpdate();
      if (failed) throw new Error("Update download failed");
      ready = release;
      prepared = false;
    } catch {
      return manual(release, "Automatic update failed. Check your connection or use the official installer.");
    }
    return install();
  }

  return function checkUpdates() {
    if (!pending) pending = check().catch(() => ({
      message: "Update check failed. Check your connection and try again; no update was installed.",
    })).finally(() => { pending = null; });
    return pending;
  };
}

module.exports = { createUpdates, publishedReleases, latestRelease, installerNames, installerURL, prepareMacInstall };
