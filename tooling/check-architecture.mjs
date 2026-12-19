import { spawnSync } from "node:child_process";
import { join } from "node:path";
import { layout } from "./layout.mjs";

import { checkClientImports } from "./development/check-client-imports.mjs";

const { repository } = layout();
const violations = checkClientImports(join(repository, "packages"));
if (violations.length) throw new Error("Client boundary violations:\n" + violations.join("\n"));
const python = join(repository, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const result = spawnSync(python, ["-m", "tooling.module_boundaries"], { cwd: repository, stdio: "inherit" });
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
