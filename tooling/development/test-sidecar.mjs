import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { layout } from "../layout.mjs";
import { verifyRuntime } from "../packaging/native-runtime.mjs";

const { repository, artifacts } = layout();
const runtime = resolve(repository, "desktop-resources/core-runtime");
const receipt = JSON.parse(readFileSync(join(runtime, "studio-runtime.json"), "utf8"));
assert.match(receipt.sourceHash, /^[a-f0-9]{64}$/);
assert.ok(verifyRuntime(runtime, receipt.sourceHash), "Run npm run prepare:sidecar first.");
const home = join(artifacts, "studio-client/tmp");
mkdirSync(home, { recursive: true });

// Use the same self-contained exercise as a machine with only the distribution.
const runner = join(runtime, "browser_sdk", "node.exe");
const script = join(import.meta.dirname, "portable-service.mjs");
const result = spawnSync(runner, [script], {
  cwd: home,
  windowsHide: true,
  stdio: "inherit",
  env: {
    SystemRoot: process.env.SystemRoot,
    PATH: join(process.env.SystemRoot, "System32"),
    TEMP: home,
    TMP: home,
  },
});
if (result.error) throw result.error;
assert.equal(result.status, 0, "Packaged CoreService failed the standalone exercise.");
