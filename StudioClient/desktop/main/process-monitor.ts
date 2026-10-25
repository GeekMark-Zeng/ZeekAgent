import { spawn } from "node:child_process";
import { join } from "node:path";
import type { Socket } from "node:net";
export function startProcessMonitor(runtime: string, path: string, report: (event: string, fields?: unknown) => void) {
  const child = spawn(join(runtime, "python.exe"), ["-I", "-u", join(runtime, "studio_monitor.py"), "--pid", String(process.pid), "--log", path],
    { windowsHide: true, detached: true, stdio: ["pipe", "ignore", "pipe"] });
  child.on("error", () => report("process_monitor_failed"));
  child.stdin!.on("error", () => {});
  child.unref();
  (child.stdin as Socket).unref();
  let recorded = 0;
  child.stderr!.on("data", (chunk: Buffer) => {
    if (recorded < 8192) report("process_monitor_error", { detail: chunk.toString("utf8").slice(0, 8192 - recorded) });
    recorded += chunk.length;
  });
  (child.stderr as Socket).unref();
  return { child, shutdown: () => new Promise<void>(resolve => {
    const input = child.stdin!;
    if (input.destroyed || input.writableEnded) { resolve(); return; }
    const timer = setTimeout(() => { input.destroy(); resolve(); }, 1000);
    input.end("shutdown\n", () => { clearTimeout(timer); input.destroy(); resolve(); });
  }) };
}
