import { lstat } from "node:fs/promises";
import { dirname, isAbsolute, join } from "node:path";
import { failure } from "../transport/errors";

function missing() {
  return failure(
    "sidecar_missing",
    "Bundled CoreService is missing. Run npm run prepare:sidecar or reinstall Studio.",
  );
}

// Profiles, pages and server replies never participate in executable selection.
export function bundledRuntime(directory: string) {
  if (!isAbsolute(directory)) throw missing();
  return {
    supervisor: join(directory, "zeekagent-supervisor.exe"),
    server: join(directory, "zeekagent-server.exe"),
    monitor: join(directory, "zeekagent-monitor.exe"),
    browser: join(directory, "zeekagent-browser-worker.exe"),
    cli: join(directory, "zeekagent.exe"),
    migrate: join(directory, "zeekagent-migrate.exe"),
  };
}

export async function requireBundledFile(path: string) {
  const [directory, entry, pending] = await Promise.all([
    lstat(dirname(path)).catch(() => null),
    lstat(path).catch(() => null),
    lstat(dirname(path) + ".swap").then(() => true, error => error.code !== "ENOENT"),
  ]);
  if (pending || !directory?.isDirectory() || !entry?.isFile() || !entry.size) throw missing();
}
