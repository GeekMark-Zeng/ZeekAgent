import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

const studio = resolve(import.meta.dirname, "../..");
const result = spawnSync(
  resolve(studio, "desktop-resources/core-runtime/python.exe"),
  ["-I", resolve(studio, "apps/desktop/sidecar/tests/test_bundle.py"), ...process.argv.slice(2)],
  { cwd: studio, stdio: "inherit", windowsHide: true },
);
if (result.error) throw result.error;
process.exit(result.status ?? 1);
