import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join } from "node:path";

import { layout } from "./layout.mjs";

const { repository, artifacts } = layout();
const local = join(repository, ".tools", "bootstrap", "Scripts", "uv.exe");
const uv = process.env.STUDIO_UV || (existsSync(local) ? local : "uv");
const python = join(repository, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const [task, ...args] = process.argv.slice(2);
const commands = new Map([
  ["setup", [uv, "sync", "--locked"]],
  ["serve", [python, "-m", "zeekagent", "--data-dir", join(artifacts, "core-service", "local")]],
  ["schemas", [python, "-m", "tooling.codegen.runtime_contracts"]],
  ["cli", [python, "-m", "zeekagent"]],
  ["test", [python, "-m", "pytest"]],
]);

const command = commands.get(task);
if (!command) throw new Error("Expected setup, serve, cli or test.");
const [file, ...fixed] = command;
const env = { ...process.env };
if (task === "setup") {
  const managed = join(repository, ".tools", "python");
  if (existsSync(managed)) env.UV_PYTHON_INSTALL_DIR ??= managed;
  env.UV_CACHE_DIR ??= join(repository, ".uv-cache");
}
const result = spawnSync(file, [...fixed, ...args], { cwd: repository, stdio: "inherit", env });
if (result.error) {
  console.error(result.error.message);
  if (result.error.code === "ENOENT") {
    console.error(task === "setup" ? "Install uv or set STUDIO_UV." : "Run npm run core:setup first.");
  }
}
process.exitCode = result.status ?? 1;
