import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import { layout } from "../../tooling/layout.mjs";

const { repository: core } = layout();
const test = "tests/benchmarks/test_hyperagent_saturation.py";
if (process.platform !== "win32") throw new Error("The saturation gate requires the native Windows host.");
const result = spawnSync(process.execPath, [resolve(import.meta.dirname, "../../tooling/core.mjs"), "test",
  "-q", "-s", "-p", "no:cacheprovider", test], {
  cwd: core, stdio: "inherit", env: { ...process.env, ZEEK_HYPER_SATURATION: "1" },
});
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
