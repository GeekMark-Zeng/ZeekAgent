import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { layout } from "../../tooling/layout.mjs";
import { checkedRuntime, runtime } from "./runtime.mjs";

const { repository: core } = layout();
const flags = process.argv.slice(2);
const modes = ["--endurance", "--day", "--smoke", "--screenshots", "--studio"];
if (flags.length > 1 || (flags.length && !modes.includes(flags[0]))) {
  throw new Error("Expected npm run eval:load [-- " + modes.join("|") + "].");
}
const mode = flags[0]?.slice(2) ?? "saturation";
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
console.log("Workload:", mode, "Peer image:", receipt.sourceHash, "Manifest:", receipt.receiptHash);

// One owned root per trial. Mask the checkout from workspace Git discovery.
const base = join(core, ".dev/studio-client/tmp");
mkdirSync(base, { recursive: true });
const parent = realpathSync(base);
const scratch = mkdtempSync(join(parent, "zeek-load-"));
try {
  const result = spawnSync(
    process.execPath,
    [resolve(import.meta.dirname, "../../tests/benchmarks/driver.mjs"), mode, scratch],
    {
      cwd: core,
      stdio: "inherit",
      windowsHide: true,
      timeout: { endurance: 5_200_000, day: 86_800_000, studio: 600_000, smoke: 400_000 }[mode] ?? 200_000,
      env: {
        ...process.env,
        ZEEK_TEST_NATIVE_BROWSER: runtime,
        ZEEK_LOAD_MANIFEST: receipt.receiptHash,
        ZEEK_HYPER_SATURATION: "1",
        GIT_CEILING_DIRECTORIES: scratch,
      },
    },
  );
  if (result.error) throw result.error;
  if (result.status === 0 && checkedRuntime().receiptHash !== receipt.receiptHash) {
    throw new Error("The packaged runtime changed during measurement. Discard this sample.");
  }
  process.exitCode = result.status ?? 1;
} finally {
  if (dirname(scratch) !== parent || realpathSync(scratch) !== scratch) {
    throw new Error("Unexpected saturation test directory.");
  }
  rmSync(scratch, { recursive: true, maxRetries: 12, retryDelay: 200 });
}
