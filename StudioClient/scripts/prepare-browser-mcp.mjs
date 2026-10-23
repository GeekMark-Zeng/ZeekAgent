import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import { cpSync, existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";

// Prepare only at build time. Runtime tasks cannot install or replace this preset.
export function prepareBrowserMcp(source, destination) {
  const npm = join(
    dirname(process.execPath),
    "node_modules/npm/bin/npm-cli.js",
  );
  if (!existsSync(npm))
    throw new Error("The build requires a Node distribution with npm.");
  const digest = createHash("sha256")
    .update(readFileSync(join(source, "package-lock.json")))
    .digest("hex");
  const marker = join(source, "node_modules/.zeek-browser-lock");
  const run = (args) => {
    const result = spawnSync(process.execPath, args, {
      cwd: source,
      env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: "0" },
      windowsHide: true,
      stdio: "inherit",
    });
    if (result.error) throw result.error;
    if (result.status !== 0)
      throw new Error("Pinned browser MCP preparation failed.");
  };
  if (!existsSync(marker) || readFileSync(marker, "utf8") !== digest) {
    run([npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"]);
    writeFileSync(marker, digest);
  }
  run([join(source, "node_modules/playwright/cli.js"), "install", "webkit"]);
  cpSync(source, destination, { recursive: true });
  cpSync(process.execPath, join(destination, "node.exe"));
}
