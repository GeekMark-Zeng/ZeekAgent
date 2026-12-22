import { readFile, mkdir, open, rename, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { randomUUID } from "node:crypto";
import type { ConnectionInfo, ConnectionMode } from "../../../packages/client-sdk/protocol";
import { validateEndpoint } from "../transport/contract";
import { failure } from "../transport/errors";
import type { ServicePaths } from "./paths";
import { OwnedService } from "./process";
import type { DiagnosticLog } from "../main/diagnostics";

interface ConnectionConfig {
  mode: ConnectionMode;
  endpoint: string;
}
export class ServiceManager {
  private process?: OwnedService;
  private serial = Promise.resolve();
  private stop = new AbortController();
  private config?: ConnectionConfig;
  private prepared?: Promise<ConnectionInfo>;
  constructor(
    readonly paths: ServicePaths,
    private diagnostic: DiagnosticLog,
    private startupTimeout = 60000,
  ) {}

  preconnect(): void {
    if (this.prepared || this.stop.signal.aborted) return;
    this.prepared = this.connect();
    // Keep failure on the original promise so the normal renderer connection can
    // display it. Background preparation must not cause an unhandled rejection.
    void this.prepared.catch(() => {});
  }

  connect(
    endpoint?: string | null,
    mode?: ConnectionMode | null,
  ): Promise<ConnectionInfo> {
    const prepared = this.prepared;
    this.prepared = undefined;
    if (prepared && endpoint == null && mode == null) {
      return prepared.then((info) => {
        this.requireActive();
        // The supervisor may have stopped between prewarming and attachment.
        return info.mode === "managed" && !this.process?.running ? this.connect() : info;
      });
    }
    const result = this.serial
      .catch(() => {})
      .then(() => this.configure(endpoint, mode));
    this.serial = result.then(
      () => {},
      () => {},
    );
    return result;
  }
  private requireActive() {
    if (this.stop.signal.aborted)
      throw failure("studio_exiting", "Studio is shutting down.");
  }
  private async configure(
    endpoint?: string | null,
    mode?: ConnectionMode | null,
  ): Promise<ConnectionInfo> {
    this.requireActive();
    if (!this.config) {
      let config: unknown;
      try {
        config = JSON.parse(await readFile(this.paths.configPath, "utf8"));
      } catch (error) {
        if ((error as NodeJS.ErrnoException).code !== "ENOENT")
          throw failure(
            "configuration_error",
            "Unable to read connection.json. Repair the file before starting Studio.",
          );
        config = { mode: "managed", endpoint: "http://127.0.0.1:8765" };
      }
      const value = config as ConnectionConfig;
      if (
        !value ||
        !["managed", "external"].includes(value.mode) ||
        typeof value.endpoint !== "string"
      )
        throw failure(
          "configuration_error",
          "Connection configuration requires a valid mode and endpoint.",
        );
      validateEndpoint(value.endpoint);
      this.requireActive();
      this.config = value;
    }
    const config = { ...this.config };
    if (mode) config.mode = mode;
    if (endpoint != null) config.endpoint = validateEndpoint(endpoint).href;
    validateEndpoint(config.endpoint);
    if (endpoint != null || mode) await this.save(config);
    this.requireActive();
    this.config = config;
    if (config.mode === "external")
      return {
        ...config,
        data_dir: null,
        log_path: null,
        diagnostic_log_path: this.paths.diagnosticPath,
      };
    if (!this.process?.running) {
      await this.process?.shutdown();
      this.requireActive();
      this.process = await OwnedService.start(
        this.paths,
        this.stop.signal,
        this.diagnostic,
        this.startupTimeout,
      );
      // Keep ownership so shutdown can settle a late arrival without
      // publishing a connection to a service that is already closing.
      this.requireActive();
    }
    return {
      mode: "managed",
      endpoint: this.process.endpoint,
      data_dir: this.process.dataDir,
      log_path: this.paths.logPath,
      diagnostic_log_path: this.paths.diagnosticPath,
    };
  }
  runtimePaths(endpoint: string) {
    if (
      this.stop.signal.aborted ||
      this.config?.mode !== "managed" ||
      !this.process?.running ||
      this.process.endpoint !== endpoint
    )
      throw failure(
        "managed_service_required",
        "Local adapter inspection is available only for the active built-in service.",
      );
    return { ...this.paths, dataDir: this.process.dataDir };
  }
  browserPairingKey(endpoint: string): string | null {
    return !this.stop.signal.aborted &&
      this.config?.mode === "managed" &&
      this.process?.running &&
      this.process.endpoint === endpoint
      ? this.process.browserKey
      : null;
  }
  private async save(config: ConnectionConfig) {
    const directory = dirname(this.paths.configPath);
    await mkdir(directory, { recursive: true });
    const path = join(directory, `.connection-${randomUUID()}.tmp`);
    try {
      const file = await open(path, "wx", 0o600);
      try {
        await file.writeFile(JSON.stringify(config));
        await file.sync();
      } finally {
        await file.close();
      }
      await rename(path, this.paths.configPath);
    } finally {
      await rm(path, { force: true });
    }
  }
  async shutdown() {
    this.stop.abort();
    this.prepared = undefined;
    await this.serial;
    await this.process?.shutdown();
    await this.diagnostic.flush();
  }
}
