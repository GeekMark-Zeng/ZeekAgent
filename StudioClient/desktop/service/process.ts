import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { open, mkdir, stat, rename, rm } from "node:fs/promises";
import { randomBytes, randomUUID } from "node:crypto";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as sleep } from "node:timers/promises";
import type { ServicePaths } from "./paths";
import { failure } from "../transport/errors";
import type { DiagnosticLog } from "../main/diagnostics";
import { ServiceError } from "../../packages/client-sdk/protocol";

export class OwnedService {
  private stopped = false;
  private stopping?: Promise<void>;
  private exited: Promise<void>;
  private constructor(
    readonly endpoint: string,
    readonly child: ChildProcessWithoutNullStreams,
    private diagnostic: DiagnosticLog,
    exited: Promise<void>,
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
    debugpy?: string,
  ) {
    const python = join(paths.runtime, "python.exe");
    for (const path of [
      python,
      join(paths.runtime, "studio_supervisor.py"),
      join(paths.runtime, "studio_sdk_rebase.py"),
      join(paths.runtime, "studio_core.py"),
    ]) {
      if (!(await stat(path).catch(() => null))?.isFile())
        throw failure(
          "sidecar_missing",
          "Bundled CoreService is missing. Run npm run prepare:sidecar or reinstall Studio.",
        );
    }
    await mkdir(paths.dataDir, { recursive: true });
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
      python,
      [
        "-I",
        "-u",
        join(paths.runtime, "studio_supervisor.py"),
        "service",
        "--data-dir",
        paths.dataDir,
        "--nonce",
        nonce,
        ...(debugpy ? ["--debugpy", debugpy] : []),
      ],
      {
        cwd: paths.dataDir,
        windowsHide: true,
        stdio: ["pipe", "pipe", log.fd],
        env: { ...process.env, PYTHONFAULTHANDLER: "1" },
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
      browserKey,
    );
    diagnostic.record("service_started", { pid: child.pid });
    let maintenanceAction: "upgrade" | "compact" | undefined;
    try {
      const endpoint = await new Promise<string>((resolve, reject) => {
        let childPid = 0;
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
        // An interactive breakpoint can hold startup; cancellation and child-exit checks still apply.
        const timer = debugpy ? undefined : setTimeout(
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
              debugpy
                ? "CoreService exited during startup. Check the Python debugger on 127.0.0.1:5678 and the sidecar log."
                : "Bundled CoreService exited before becoming ready. Check the sidecar log and data directory lock.",
            ),
          );
        child.once("exit", onExit);
        child.once("error", onExit);
        stop.addEventListener("abort", abort, { once: true });
        const clear = () => {
          clearTimeout(timer);
          stop.removeEventListener("abort", abort);
          child.off("exit", onExit);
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
              if (!Number.isSafeInteger(value.pid) || value.pid <= 0)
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
              if (value.reason === "sdk_runtime_unavailable")
                throw failure(
                  "sidecar_sdk_unavailable",
                  "An installed SDK environment cannot use this desktop Python. Its dependencies and task progress were preserved. Check the runtime version and path ownership.",
                );
              if (
                value.reason === "database_incompatible" &&
                (value.maintenance_action === "upgrade" || value.maintenance_action === "compact")
              ) {
                maintenanceAction = value.maintenance_action;
                throw failure(
                  maintenanceAction === "upgrade"
                    ? "sidecar_database_upgrade_required"
                    : "sidecar_database_compaction_required",
                  "Close Studio and run the offline maintenance command in PowerShell, then reopen Studio.",
                );
              }
              throw failure(
                value.reason === "database_incompatible"
                  ? "sidecar_database_incompatible"
                  : "sidecar_start_failed",
                "This data directory cannot be opened by the current service. Existing files were preserved. Check the service log.",
              );
            }
            const url = new URL(value.endpoint);
            if (
              !childPid ||
              value.pid !== childPid ||
              url.protocol !== "http:" ||
              url.hostname !== "127.0.0.1" ||
              !url.port ||
              url.pathname !== "/" ||
              url.username ||
              url.password ||
              url.search ||
              url.hash
            )
              throw failure(
                "sidecar_protocol",
                "Sidecar readiness identity did not match this launch.",
              );
            done(() => resolve(url.href));
          } catch (error) {
            reject(error);
          }
        });
        if (stop.aborted) abort();
      });
      diagnostic.record("service_ready", { pid: child.pid });
      return new OwnedService(endpoint, child, diagnostic, exited, browserKey);
    } catch (error) {
      await temporary.shutdown();
      if (error instanceof ServiceError) {
        const quote = (path: string) => "'" + path.replaceAll("'", "''") + "'";
        error.detail.details = {
          log_path: paths.logPath,
          data_dir: paths.dataDir,
          ...(maintenanceAction && {
            maintenance_command: [
              "&", quote(python), "-I -m zeekagent database --data-dir",
              quote(paths.dataDir), maintenanceAction,
            ].join(" "),
          }),
        };
      }
      throw error;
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
