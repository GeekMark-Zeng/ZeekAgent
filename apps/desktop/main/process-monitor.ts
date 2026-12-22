import { bundledRuntime, requireBundledFile } from "../runtime/bundled";
import { spawn } from "node:child_process";
import { dirname } from "node:path";
import { mkdir, writeFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";

export function startProcessMonitor(
  runtime: string,
  path: string,
  report: (event: string, fields?: unknown) => void,
) {
  const control = `${path}.${process.pid}.${randomUUID()}.shutdown`;
  const ready = (async () => {
    const { monitor } = bundledRuntime(runtime);
    await requireBundledFile(monitor);
    await mkdir(dirname(path), { recursive: true });
    await new Promise<void>((resolve, reject) => {
      // Electron waits for registered subprocesses during native window teardown.
      // Own only the short launcher; the independent watcher owns its own lifetime.
      const child = spawn(
        monitor,
        [
          "--pid",
          String(process.pid),
          "--log",
          path,
          "--control",
          control,
          "--ready",
          `${control}.ready`,
          "--detach",
        ],
        { cwd: runtime, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
      );
      let output = "";
      let error = "";
      const timer = setTimeout(() => {
        child.kill();
        reject(new Error("The exit monitor did not become ready."));
      }, 7000);
      child.stdout.on("data", (chunk) => {
        output = (output + chunk.toString()).slice(0, 256);
      });
      child.stderr.on("data", (chunk) => {
        error = (error + chunk.toString()).slice(0, 8192);
      });
      child.once("error", (failure) => {
        clearTimeout(timer);
        reject(failure);
      });
      child.once("close", (code) => {
        clearTimeout(timer);
        const match = /^STARTED:(\d+)\s*$/.exec(output);
        if (code === 0 && match) {
          report("process_monitor_ready", { pid: Number(match[1]) });
          resolve();
        } else {
          report("process_monitor_failed", { code, detail: error });
          reject(new Error("Unable to start the independent exit monitor."));
        }
      });
    });
  })();
  return {
    ready,
    shutdown: async () => {
      await ready;
      await writeFile(control, "shutdown\n", { flag: "wx", mode: 0o600 });
    },
  };
}
