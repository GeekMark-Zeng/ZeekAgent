import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { layout } from "../../tooling/layout.mjs";
import { checkedRuntime, runtime } from "./runtime.mjs";

const { repository: core } = layout();
const flags = process.argv.slice(2);
if (flags.length > 1 || (flags.length && flags[0] !== "--legacy")) {
  throw new Error("Expected npm run eval:load [-- --legacy].");
}
const baseline = flags[0] === "--legacy";
const test = baseline
  ? "tests/benchmarks/test_hyperagent_saturation.py"
  : "tests/benchmarks/test_native_saturation.py";
if (process.platform !== "win32") throw new Error("The saturation gate requires the native Windows host.");

// The paired host always launches a private worker. A missing supervisor used
// to leave both browser orders blocked until the end of the business timeout.
if (!existsSync(join(runtime, "zeekagent-browser-worker.exe"))) {
  throw new Error("The isolated browser runtime is missing. Run npm run prepare:sidecar before eval:load.");
}
if (!existsSync(join(core, "node_modules/electron/dist/electron.exe"))) {
  throw new Error("The Electron host is missing. Run npm run setup:electron before eval:load.");
}

const receipt = checkedRuntime();
console.log("Workload:", baseline ? "legacy" : "native", "Peer image:", receipt.sourceHash, "Manifest:", receipt.receiptHash);

// Keep Git discovery and other pytest owners outside the measured workspaces.
const parent = realpathSync(tmpdir());
const scratch = mkdtempSync(join(parent, "zeek-load-"));
try {
  const result = spawnSync(process.execPath, [
    resolve(import.meta.dirname, "../../tooling/core.mjs"), "fixtures-test",
    "-q", "-s", "-p", "no:cacheprovider", "--basetemp", join(scratch, "run"), test,
  ], {
    cwd: core, stdio: "inherit", env: {
      ...process.env,
      ZEEK_TEST_PACKAGED: "1",
      ZEEK_TEST_NATIVE_BROWSER: runtime,
      ZEEK_HYPER_SATURATION: "1",
      ZEEK_NATIVE_SATURATION: baseline ? "0" : "1",
    },
  });
  if (result.error) throw result.error;
  if (result.status === 0 && checkedRuntime().receiptHash !== receipt.receiptHash) {
    throw new Error("The packaged runtime changed during measurement. Discard this sample.");
  }
  process.exitCode = result.status ?? 1;
} finally {
  if (dirname(scratch) !== parent || realpathSync(scratch) !== scratch) {
    throw new Error("Unexpected saturation test directory.");
  }
  rmSync(scratch, { recursive: true, maxRetries: 5, retryDelay: 200 });
}
