import { bundledRuntime, requireBundledFile } from "../runtime/bundled";
import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { open, lstat, mkdir, stat, rename, rm } from "node:fs/promises";
import { randomBytes, randomUUID } from "node:crypto";
import { basename, dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as sleep } from "node:timers/promises";
import type { ServicePaths } from "./paths";
import { failure } from "../transport/errors";
import type { DiagnosticLog } from "../main/diagnostics";
import { ServiceError } from "../../../packages/client-sdk/protocol";

async function directory(path: string) {
  try {
    return (await lstat(path)).isDirectory();
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT") return undefined;
    return false;
  }
}

async function prepareDirectory(dataDir: string) {
  const [paired, retired] = /^(core|core-dev)$/i.test(basename(dataDir))
    ? await Promise.all([directory(dataDir + ".native"), directory(dataDir + ".retired")])
    : [];
  if (paired === false || retired === false || ((paired || retired) && !(await directory(dataDir)))) {
    throw failure(
      "sidecar_database_incompatible",
      "This data directory cannot be opened by the current service. Existing files were preserved. Check the service log.",
    );
  }
  if (!paired && !retired) await mkdir(dataDir, { recursive: true });
  return !!paired;
}

// Classify only after a rejected open. Never use file markers to authorize a launch.
async function databaseState(path: string) {
  if (/^core(?:-dev)?\.native$/i.test(basename(path))) return "paired";
  const marker = async (name: string) => lstat(join(path, name)).catch((error: NodeJS.ErrnoException) =>
    error.code === "ENOENT" ? null : undefined,
  );
  const [old, native, restore] = await Promise.all(
    ["zeek.db", "native.sqlite3", "restore.pending.json"].map(marker),
  );
  return old?.isFile() && native === null && restore === null ? "legacy" : "unknown";
}

async function reportFailure(error: unknown, paths: ServicePaths, migrate: string): Promise<never> {
  if (error instanceof ServiceError) {
    error.detail.details = {
      log_path: paths.logPath,
      diagnostic_log_path: paths.diagnosticPath,
      data_dir: paths.dataDir,
      ...(error.code === "sidecar_database_incompatible" && {
        database_state: await databaseState(paths.dataDir),
        migration_help_command: "& '" + migrate.replaceAll("'", "''") + "' --help",
      }),
    };
  }
  throw error;
}

export class OwnedService {
  private stopped = false;
  private stopping?: Promise<void>;
  private exited: Promise<void>;
  private constructor(
    readonly endpoint: string,
    readonly child: ChildProcessWithoutNullStreams,
    private diagnostic: DiagnosticLog,
    exited: Promise<void>,
    readonly dataDir: string,
    readonly browserKey = "",
  ) {
    this.exited = exited;
  }
  get running() {
    return (
      !this.stopped &&
      this.child.exitCode === null &&
      this.child.signalCode === null
    );
  }

  static async start(
    paths: ServicePaths,
    stop: AbortSignal,
    diagnostic: DiagnosticLog,
    timeout = 60000,
  ) {
    const runtime = bundledRuntime(paths.runtime);
    await Promise.all(Object.values(runtime).map(requireBundledFile));
    if (stop.aborted) throw failure("studio_exiting", "Studio is shutting down.");
    const paired = await prepareDirectory(paths.dataDir).catch(error => reportFailure(error, paths, runtime.migrate));
    const dataDir = paired ? paths.dataDir + ".native" : paths.dataDir;
    await mkdir(dirname(paths.logPath), { recursive: true });
    if (
      ((await stat(paths.logPath).catch(() => null))?.size ?? 0) >
      2 * 1024 * 1024
    ) {
      await rm(`${paths.logPath}.previous`, { force: true });
      await rename(paths.logPath, `${paths.logPath}.previous`);
    }
    const log = await open(paths.logPath, "a");
    const nonce = randomUUID();
    const child = spawn(
      runtime.supervisor,
      ["service", "--data-dir", paths.dataDir, "--nonce", nonce],
      {
        cwd: paths.runtime,
        windowsHide: true,
        stdio: ["pipe", "pipe", log.fd],
      },
    ) as ChildProcessWithoutNullStreams;
    child.stdin.on("error", () => {});
    const browserKey = randomBytes(32).toString("hex");
    child.stdin.write("browser_pair " + browserKey + "\n");
    const exited = new Promise<void>((resolve) => {
      const end = () => {
        void log.close();
        resolve();
      };
      child.once("exit", (code, signal) => {
        diagnostic.record("service_exit_observed", { code, signal });
        end();
      });
      child.once("error", end);
    });
    const temporary = new OwnedService(
      "",
      child,
      diagnostic,
      exited,
      paths.dataDir,
      browserKey,
    );
    diagnostic.record("service_started", { pid: child.pid });
    try {
      let childPid = 0;
      const endpoint = await new Promise<string>((resolve, reject) => {
        const lines = createInterface({ input: child.stdout });
        let bytes = 0;
        const checkSize = (chunk: Buffer) => {
          bytes += chunk.length;
          if (bytes > 1024 * 1024)
            reject(
              failure(
                "sidecar_protocol",
                "Sidecar readiness output exceeds its limit.",
              ),
            );
        };
        child.stdout.on("data", checkSize);
        const timer = setTimeout(
          () =>
            reject(
              failure(
                "sidecar_timeout",
                "Bundled CoreService did not become ready within the startup deadline.",
              ),
            ),
          timeout,
        );
        const abort = () =>
          reject(failure("studio_exiting", "Studio is shutting down."));
        const onExit = () =>
          reject(
            failure(
              "sidecar_exited",
              "Bundled CoreService exited before becoming ready. Check the sidecar log and data directory lock.",
            ),
          );
        // Wait for the final stdout notice even when the child exits immediately.
        child.once("close", onExit);
        child.once("error", onExit);
        stop.addEventListener("abort", abort, { once: true });
        const clear = () => {
          clearTimeout(timer);
          stop.removeEventListener("abort", abort);
          child.off("close", onExit);
          child.off("error", onExit);
          child.stdout.off("data", checkSize);
          lines.removeAllListeners("line");
          lines.close();
          child.stdout.resume();
        };
        const done = (action: () => void) => {
          clear();
          action();
        };
        const originalReject = reject;
        reject = (error) => done(() => originalReject(error));
        lines.on("line", (line) => {
          try {
            const [kind, raw] = [
              line.slice(0, line.indexOf(" ")),
              line.slice(line.indexOf(" ") + 1),
            ];
            if (
              ![
                "STUDIO_CHILD_STARTED",
                "STUDIO_CORE_READY",
                "STUDIO_CORE_ERROR",
              ].includes(kind)
            )
              return;
            const value = JSON.parse(raw);
            if (value.nonce !== nonce)
              throw failure(
                "sidecar_protocol",
                "Sidecar startup identity did not match this launch.",
              );
            if (kind === "STUDIO_CHILD_STARTED") {
              if (childPid || !Number.isSafeInteger(value.pid) || value.pid <= 0 || value.pid > 0xffffffff)
                throw failure(
                  "sidecar_protocol",
                  "Invalid sidecar process identity.",
                );
              childPid = value.pid;
              return;
            }
            if (kind === "STUDIO_CORE_ERROR") {
              if (value.reason === "data_directory_busy")
                throw failure(
                  "sidecar_data_directory_busy",
                  "Another service owns this data directory. Close its client before starting Studio.",
                );
              throw failure(
                value.reason === "database_incompatible"
                  ? "sidecar_database_incompatible"
                  : "sidecar_start_failed",
                "This data directory cannot be opened by the current service. Existing files were preserved. Check the service log.",
              );
            }
            if (typeof value.endpoint !== "string" || !/^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/.test(value.endpoint))
              throw failure("sidecar_protocol", "Invalid service endpoint.");
            const url = new URL(value.endpoint);
            if (
              !childPid ||
              value.pid !== childPid ||
              (value.paired_profile ?? false) !== paired ||
              !url.port
            )
              throw failure(
                "sidecar_protocol",
                "Sidecar readiness identity did not match this launch.",
              );
            done(() => resolve(url.href));
          } catch (error) {
            reject(error instanceof ServiceError ? error : failure("sidecar_protocol", "Invalid service notice."));
          }
        });
        if (stop.aborted) abort();
      });
      diagnostic.record("service_ready", { pid: child.pid, service_pid: childPid });
      return new OwnedService(endpoint, child, diagnostic, exited, dataDir, browserKey);
    } catch (error) {
      await temporary.shutdown();
      return reportFailure(error, { ...paths, dataDir }, runtime.migrate);
    }
  }

  shutdown() {
    if (this.stopping) return this.stopping;
    this.stopped = true;
    this.stopping = (async () => {
      this.diagnostic.record("service_stop_requested", { pid: this.child.pid });
      this.child.stdin.end("shutdown\n");
      const timer = new AbortController();
      const done = await Promise.race([
        this.exited.then(() => true),
        sleep(22000, undefined, { signal: timer.signal }).then(
          () => false,
          () => true,
        ),
      ]);
      timer.abort();
      if (!done) {
        this.child.kill();
        await this.exited;
      }
      this.diagnostic.record("service_stopped", { pid: this.child.pid });
    })();
    return this.stopping;
  }
}
