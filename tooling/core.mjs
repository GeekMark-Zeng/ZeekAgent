import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

import { nativeCommand } from "./development/core-command.mjs";
import { layout } from "./layout.mjs";

const { repository } = layout();
const [task, ...args] = process.argv.slice(2);
const env = { ...process.env };

function command() {
  // Only the pre-cutover exporter, test fixtures and frozen schema checks use this environment.
  if (task === "fixtures-setup") {
    const managed = join(repository, ".tools", "python");
    if (existsSync(managed)) env.UV_PYTHON_INSTALL_DIR ??= managed;
    env.UV_CACHE_DIR ??= join(repository, ".uv-cache");
    const local = join(repository, ".tools", "bootstrap", "Scripts", "uv.exe");
    return [env.STUDIO_UV || (existsSync(local) ? local : "uv"), "sync", "--locked", ...args];
  }
  const module = new Map([
    ["schemas", "tooling.codegen.runtime_contracts"],
    ["fixtures-test", "pytest"],
    ["fixtures-architecture", "tooling.module_boundaries"],
  ]).get(task);
  if (module) {
    const python = join(repository, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
    return [python, "-m", module, ...args];
  }
  return ["cargo", ...nativeCommand(task, args, repository)];
}

const [file, ...argv] = command();
const result = spawnSync(file, argv, { cwd: repository, stdio: "inherit", env, windowsHide: true });
if (result.error) {
  console.error(result.error.message);
  if (result.error.code === "ENOENT") {
    if (file === "cargo") console.error("Install the Rust toolchain and run npm run core:setup.");
    else console.error(task === "fixtures-setup" ? "Install uv or set STUDIO_UV." : "Run npm run fixtures:setup first.");
  }
}
process.exitCode = result.status ?? 1;
