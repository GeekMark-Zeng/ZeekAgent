import { execFileSync } from "node:child_process";
import { isAbsolute, resolve } from "node:path";

export function buildHelper(name) {
  const args = ["build", "--locked", "--offline", "-p", "zeekagent-eval", "--bin", name, "--message-format=json"];
  if (name === "zeekagent-replay-job") args.push("--no-default-features");
  const output = execFileSync("cargo", args, {
    cwd: resolve(import.meta.dirname, "../.."),
    encoding: "utf8",
    windowsHide: true,
    maxBuffer: 32 * 1024 * 1024,
    timeout: 120_000,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const records = output
    .trim()
    .split(/\r?\n/)
    .filter(Boolean)
    .map((row) => JSON.parse(row));
  const files = records.filter((r) => r.reason === "compiler-artifact" && r.target.name === name && r.executable);
  if (files.length !== 1 || !isAbsolute(files[0].executable)) {
    throw new Error("Failed to select a single native evaluation helper.");
  }
  return files[0].executable;
}
