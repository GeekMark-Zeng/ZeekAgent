import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { basename, dirname, join, resolve } from "node:path";
import { preparePinnedNode } from "./prepare-node-license.mjs";

// Only the reviewed runtime and its exact dependency set can be opened by
// the service. Validate the same files before shipping a partially stale cache.
export function verifyWebKit(core, lock) {
  const hash = createHash("sha256");
  for (const file of lock.files) {
    const digest = createHash("sha256").update(readFileSync(join(core, file))).digest();
    hash.update(file).update("\0").update(digest);
  }
  if (hash.digest("hex") !== lock.sha256)
    throw new Error("WebKit files differ from the pinned build.");
}

// Installation happens only during the trusted application build.
export async function prepareBrowserSdk(source, destination, cache) {
  [source, destination, cache] = [source, destination, cache].map((path) =>
    resolve(path),
  );
  const npm = join(
    dirname(process.execPath),
    "node_modules/npm/bin/npm-cli.js",
  );
  if (!existsSync(npm))
    throw new Error("The build requires a Node distribution with npm.");
  mkdirSync(cache, { recursive: true });
  // Old wheel data and caches must not reintroduce the retired browser backend.
  for (const name of [
    "webview2.cjs",
    "host.exe",
    "host-build.json",
    "WEBVIEW2-LICENSE.txt",
  ]) {
    rmSync(join(cache, name), { force: true });
    rmSync(join(destination, name), { force: true });
  }
  for (const name of [
    "package.json",
    "package-lock.json",
    "launch.cjs",
    "scenario-runner.cjs",
    "electron.cjs",
    "electron-touch.cjs",
    "electron-dialogs.cjs",
    "dialogs.cjs",
    "file-selection.cjs",
    "actions.cjs",
    "form-evidence.cjs",
    "stored-backup.cjs",
    "observations.cjs",
    "preview.cjs",
    "schemas.json",
  ])
    cpSync(join(source, name), join(cache, name));
  const marker = join(cache, "node_modules/.zeek-browser-lock");
  const digest = createHash("sha256")
    .update(readFileSync(join(source, "package-lock.json")))
    .digest("hex");
  const run = (args) => {
    const result = spawnSync(process.execPath, args, {
      cwd: cache,
      env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: "0" },
      windowsHide: true,
      stdio: "inherit",
    });
    if (result.error || result.status !== 0)
      throw new Error(
        "Pinned browser SDK preparation failed: " +
          (result.error || result.status),
      );
  };
  if (!existsSync(marker) || readFileSync(marker, "utf8") !== digest) {
    run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]);
    writeFileSync(marker, digest);
  }
  const core = join(cache, "node_modules/playwright-core");
  const lock = JSON.parse(readFileSync(join(source, "webkit-runtime.json"), "utf8"));
  if (!existsSync(join(core, ".local-browsers", "webkit-" + lock.revision, "INSTALLATION_COMPLETE"))) {
    run([join(core, "cli.js"), "install", "webkit"]);
  }
  verifyWebKit(core, lock);
  cpSync(cache, destination, {
    recursive: true,
    filter: (file) =>
      basename(file) !== "native" &&
      !(dirname(file) === cache && /^node(?:-v|\.exe$)/i.test(basename(file))),
  });
  await preparePinnedNode(destination, cache);
}
