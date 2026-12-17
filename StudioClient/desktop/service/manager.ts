import { readFile, mkdir, open, rename, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { randomUUID } from "node:crypto";
import { ServiceError, type ConnectionInfo, type ConnectionMode } from "../../src/bridge/protocol";
import { validateEndpoint } from "../transport/contract";
import { failure } from "../transport/errors";
import type { ServicePaths } from "./paths";
import { OwnedService } from "./process";
import { upgradeDatabase } from "./upgrade";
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
  private upgradeAttempted = false;
  private upgrading = false;
  private upgradeListeners = new Set<(active: boolean) => void>();
  constructor(
    readonly paths: ServicePaths,
    private diagnostic: DiagnosticLog,
    private startupTimeout = 60000,
    private debugpy?: string,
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
    onUpgrade?: (active: boolean) => void,
  ): Promise<ConnectionInfo> {
    const result = this.queueConnection(endpoint, mode);
    if (!onUpgrade) return result;
    this.upgradeListeners.add(onUpgrade);
    if (this.upgrading) onUpgrade(true);
    return result.finally(() => this.upgradeListeners.delete(onUpgrade));
  }
  private queueConnection(
    endpoint?: string | null,
    mode?: ConnectionMode | null,
  ): Promise<ConnectionInfo> {
    const prepared = this.prepared;
    this.prepared = undefined;
    if (prepared && endpoint == null && mode == null) return prepared;
    const result = this.serial
      .catch(() => {})
      .then(() => this.configure(endpoint, mode));
    this.serial = result.then(
      () => {},
      () => {},
    );
    return result;
  }
  private async configure(
    endpoint?: string | null,
    mode?: ConnectionMode | null,
  ): Promise<ConnectionInfo> {
    if (this.stop.signal.aborted)
      throw failure("studio_exiting", "Studio is shutting down.");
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
      this.config = this.debugpy ? { ...value, mode: "managed" } : value;
    }
    const config = { ...this.config };
    if (mode) config.mode = mode;
    if (endpoint != null) config.endpoint = validateEndpoint(endpoint).href;
    validateEndpoint(config.endpoint);
    if (endpoint != null || mode) await this.save(config);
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
      this.process = await this.startManaged();
    }
    return {
      mode: "managed",
      endpoint: this.process.endpoint,
      data_dir: this.paths.dataDir,
      log_path: this.paths.logPath,
      diagnostic_log_path: this.paths.diagnosticPath,
    };
  }
  private async startManaged(): Promise<OwnedService> {
    const start = () => OwnedService.start(
      this.paths, this.stop.signal, this.diagnostic, this.startupTimeout, this.debugpy,
    );
    try {
      return await start();
    } catch (error) {
      if (!(error instanceof ServiceError) || error.code !== "sidecar_database_upgrade_required" ||
          this.stop.signal.aborted) throw error;
      const failed = failure(
        "sidecar_database_upgrade_failed",
        "Check the service log and recovery status before retrying offline with Studio closed.",
        { details: error.detail.details },
      );
      if (this.upgradeAttempted) throw failed;
      this.upgradeAttempted = true;
      // OwnedService has already stopped the failed launch. Keep the manager's
      // serial slot until the CLI exits, including during application shutdown.
      this.upgrading = true;
      for (const notify of this.upgradeListeners) notify(true);
      this.diagnostic.record("database_upgrade_started");
      try {
        await upgradeDatabase(this.paths);
        this.diagnostic.record("database_upgrade_completed");
      } catch {
        this.diagnostic.record("database_upgrade_failed");
        throw failed;
      } finally {
        this.upgrading = false;
        for (const notify of this.upgradeListeners) notify(false);
      }
      if (this.stop.signal.aborted) throw failure("studio_exiting", "Studio is shutting down.");
      return start();
    }
  }
  runtimePaths(endpoint: string) {
    if (
      this.config?.mode !== "managed" ||
      !this.process?.running ||
      this.process.endpoint !== endpoint
    )
      throw failure(
        "managed_service_required",
        "Install SDK dependencies in the built-in service, or use the external service CLI and enter its runtime reference.",
      );
    return this.paths;
  }
  browserPairingKey(endpoint: string): string | null {
    return this.config?.mode === "managed" &&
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
    await this.serial;
    await this.process?.shutdown();
    await this.diagnostic.flush();
  }
}
