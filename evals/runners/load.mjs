import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { layout } from "../../tooling/layout.mjs";

const { repository: core } = layout();
const test = "tests/benchmarks/test_hyperagent_saturation.py";
if (process.platform !== "win32") throw new Error("The saturation gate requires the native Windows host.");

// The paired host always launches a private worker. A missing supervisor used
// to leave both browser orders blocked until the end of the business timeout.
const runtime = join(core, "desktop-resources/core-runtime");
if (!existsSync(join(runtime, "python.exe"))) {
  throw new Error("The isolated browser runtime is missing. Run npm run prepare:sidecar before eval:load.");
}
if (!existsSync(join(core, "node_modules/electron/dist/electron.exe"))) {
  throw new Error("The Electron host is missing. Run npm run setup:electron before eval:load.");
}

// Keep Git discovery and other pytest owners outside the measured workspaces.
const parent = realpathSync(tmpdir());
const scratch = mkdtempSync(join(parent, "zeek-load-"));
try {
  const result = spawnSync(process.execPath, [
    resolve(import.meta.dirname, "../../tooling/core.mjs"), "test",
    "-q", "-s", "-p", "no:cacheprovider", "--basetemp", join(scratch, "run"), test,
  ], {
    cwd: core, stdio: "inherit", env: { ...process.env, ZEEK_HYPER_SATURATION: "1" },
  });
  if (result.error) throw result.error;
  process.exitCode = result.status ?? 1;
} finally {
  if (dirname(scratch) !== parent || realpathSync(scratch) !== scratch) {
    throw new Error("Unexpected saturation test directory.");
  }
  rmSync(scratch, { recursive: true, maxRetries: 5, retryDelay: 200 });
}
