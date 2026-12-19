import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { layout } from "./layout.mjs";

import { checkClientImports } from "../StudioClient/scripts/check-client-imports.mjs";

const { core, studio } = layout();
const violations = checkClientImports(join(studio, "packages"));
if (violations.length) throw new Error("Client boundary violations:\n" + violations.join("\n"));
const python = join(core, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const result = spawnSync(python, ["tools/module_boundaries.py"], { cwd: core, stdio: "inherit" });
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
