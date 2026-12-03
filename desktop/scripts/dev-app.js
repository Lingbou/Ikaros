// Local builds have no Developer ID team to match Electron's frameworks. Release builds stay hardened/notarized.
const { spawnSync } = require("node:child_process");
const args = [require.resolve("electron-builder/cli.js"), "--dir", "--config.extraMetadata.freehandDevelopment=true"];
if (process.platform === "darwin") args.push("--config.mac.identity=-", "--config.mac.notarize=false",
  "--config.mac.hardenedRuntime=false");
const result = spawnSync(process.execPath, [...args, ...process.argv.slice(2)], { stdio: "inherit" });
process.exit(result.status ?? 1);
