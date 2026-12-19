import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const core = join(root, "CoreService");
const local = join(core, ".tools", "bootstrap", "Scripts", "uv.exe");
const uv = process.env.STUDIO_UV || (existsSync(local) ? local : "uv");
const python = join(core, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const [task, ...args] = process.argv.slice(2);
const commands = new Map([
  ["setup", [uv, "sync", "--locked"]],
  ["serve", [python, "-m", "zeekagent", "--data-dir", join(root, ".dev", "core-service", "local")]],
  ["cli", [python, "-m", "zeekagent"]],
  ["test", [python, "-m", "pytest"]],
]);

const command = commands.get(task);
if (!command) throw new Error("Expected setup, serve, cli or test.");
const [file, ...fixed] = command;
const result = spawnSync(file, [...fixed, ...args], { cwd: core, stdio: "inherit" });
if (result.error) {
  console.error(result.error.message);
  if (result.error.code === "ENOENT") {
    console.error(task === "setup" ? "Install uv or set STUDIO_UV." : "Run npm run core:setup first.");
  }
}
process.exitCode = result.status ?? 1;
