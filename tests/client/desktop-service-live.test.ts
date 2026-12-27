import { randomUUID } from "node:crypto";
import {
  copyFile,
  mkdir,
  readFile,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import { nativeRuntime, desktopFixture } from "./helpers/native-runtime";
import { basename, join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { ServiceManager } from "../../apps/desktop/service/manager";
import { bundledRuntime } from "../../apps/desktop/runtime/bundled";
import { DiagnosticLog } from "../../apps/desktop/main/diagnostics";
import { CoreClient } from "../../apps/desktop/transport/http";
import type { ServicePaths } from "../../apps/desktop/service/paths";
import { providerRuntime } from "../../apps/desktop/service/provider-runtime";
import catalog from "../../packages/client-sdk/generated/provider-support.json";

const managers: ServiceManager[] = [];
const roots: string[] = [];
afterEach(async () => {
  for (const manager of managers.splice(0).reverse()) await manager.shutdown();
  for (const root of roots.splice(0))
    await rm(root, { recursive: true, force: true });
});
async function fixture() {
  const root = await desktopFixture("studio-live");
  roots.push(root);
  const paths: ServicePaths = {
    runtime: nativeRuntime,
    dataDir: join(root, "data"),
    logPath: join(root, "core.log"),
    configPath: join(root, "connection.json"),
    diagnosticPath: join(root, "desktop.log"),
    userData: join(root, "browser"),
  };
  const log = new DiagnosticLog(paths.diagnosticPath);
  const manager = new ServiceManager(paths, log);
  managers.push(manager);
  return { root, paths, log, manager };
}
const health = (endpoint: string) =>
  new CoreClient(endpoint).request(
    {
      request_id: randomUUID(),
      operation: "getHealth",
      path: {},
      query: {},
      headers: {},
    },
    new AbortController().signal,
  );

describe.runIf(process.env.STUDIO_LIVE_RUNTIME === "1")(
  "bundled service lifecycle",
  () => {
    it("starts once for concurrent connections and reopens the same database after normal exit", async () => {
      const { manager, paths, log } = await fixture();
      const values = await Promise.all([
        manager.connect(),
        manager.connect(),
        manager.connect(),
      ]);
      expect(new Set(values.map((value) => value.endpoint)).size).toBe(1);
      expect((await health(values[0].endpoint)).status).toBe(200);
      const client = new CoreClient(values[0].endpoint);
      const sessionList = await client.request(
        {
          request_id: randomUUID(),
          operation: "listSessions",
          path: {},
          query: {},
          headers: {},
        },
        new AbortController().signal,
      );
      expect(sessionList.status).toBe(200);
      await manager.shutdown();
      await expect(health(values[0].endpoint)).rejects.toMatchObject({
        detail: { code: "connection_failed" },
      });
      const other = new ServiceManager(paths, log);
      managers.push(other);
      expect((await health((await other.connect()).endpoint)).status).toBe(200);
      expect((await stat(join(paths.dataDir, "native.sqlite3"))).isFile()).toBe(true);
    }, 60000);

    it("never delivers a preconnected endpoint to a renderer after shutdown", async () => {
      const { manager, log } = await fixture();
      const events: string[] = [];
      const record = log.record.bind(log);
      log.record = (event, fields) => {
        events.push(event);
        record(event, fields);
      };
      manager.preconnect();
      await expect.poll(() => events, { timeout: 20000 }).toContain("service_ready");
      await manager.shutdown();
      await expect(manager.connect()).rejects.toMatchObject({ detail: { code: "studio_exiting" } });
    }, 30000);

    it("does not stop an external service or create its own service data directory", async () => {
      const owner = await fixture();
      const current = await owner.manager.connect();
      const external = await fixture();
      const info = await external.manager.connect(current.endpoint, "external");
      expect(info.data_dir).toBeNull();
      expect(
        external.manager.runtimePaths.bind(external.manager, info.endpoint),
      ).toThrow("built-in service");
      await external.manager.shutdown();
      expect((await health(current.endpoint)).status).toBe(200);
      expect(await stat(external.paths.dataDir).catch(() => null)).toBeNull();
    }, 30000);

    it("respects the saved external service even if bundled files are missing", async () => {
      const { manager, paths, root } = await fixture();
      paths.runtime = join(root, "missing");
      const saved = { mode: "external", endpoint: "http://127.0.0.1:8766" };
      await writeFile(paths.configPath, JSON.stringify(saved));
      expect(await manager.connect()).toMatchObject(saved);
      expect(await readFile(paths.configPath, "utf8")).toBe(JSON.stringify(saved));
    });

    it("never falls back to an obsolete interpreter or an executable in the profile", async () => {
      const { manager, paths, root } = await fixture();
      paths.runtime = join(root, "old-bundle");
      await mkdir(paths.runtime);
      await mkdir(paths.dataDir);
      await writeFile(join(paths.runtime, "python.exe"), "");
      await writeFile(join(paths.dataDir, "zeekagent-supervisor.exe"), "");
      await expect(manager.connect()).rejects.toMatchObject({ detail: { code: "sidecar_missing" } });
    });

    it("reports an occupied directory without stopping or modifying the existing owner", async () => {
      const { manager, paths, log } = await fixture();
      const current = await manager.connect();
      const other = new ServiceManager(paths, log);
      managers.push(other);
      await expect(other.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_data_directory_busy" },
      });
      expect((await health(current.endpoint)).status).toBe(200);
    }, 30000);

    it.each(["zeek.db", "native.sqlite3"])(
      "keeps incompatible %s intact and offers offline migration help only",
      async (name) => {
        const { manager, paths } = await fixture();
        paths.dataDir = join(paths.dataDir, "Operator's profile");
        await mkdir(paths.dataDir, { recursive: true });
        const database = join(paths.dataDir, name);
        const original = Buffer.from("SQLite format 3\0preserved");
        await writeFile(database, original);
        await expect(manager.connect()).rejects.toMatchObject({
          detail: {
            code: "sidecar_database_incompatible",
            details: {
              data_dir: paths.dataDir,
              diagnostic_log_path: paths.diagnosticPath,
              database_state: name === "zeek.db" ? "legacy" : "unknown",
              migration_help_command: expect.stringMatching(/zeekagent-migrate\.exe' --help$/),
            },
          },
        });
        expect(await readFile(database)).toEqual(original);
        if (name === "zeek.db")
          expect(await stat(join(paths.dataDir, "native.sqlite3")).catch(() => null)).toBeNull();
      },
      30000,
    );

    it("does not launch an uncommitted installation even when the complete executable set is present", async () => {
      const { manager, paths, root } = await fixture();
      paths.runtime = join(root, "core-runtime");
      await mkdir(paths.runtime);
      await mkdir(paths.runtime + ".swap");
      for (const file of Object.values(bundledRuntime(nativeRuntime)))
        await copyFile(file, join(paths.runtime, basename(file)));
      await expect(manager.connect()).rejects.toMatchObject({ detail: { code: "sidecar_missing" } });
      await expect(stat(paths.dataDir)).rejects.toMatchObject({ code: "ENOENT" });
    }, 30000);

    it("cannot hide a sibling candidate by creating a missing Studio data directory", async () => {
      const { manager, paths, root } = await fixture();
      paths.dataDir = join(root, "core-dev");
      const candidate = paths.dataDir + ".native";
      await mkdir(candidate);
      await writeFile(join(candidate, "native.sqlite3"), "not verified");
      await expect(manager.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_database_incompatible" },
      });
      await expect(stat(paths.dataDir)).rejects.toMatchObject({ code: "ENOENT" });
      expect(await readFile(join(candidate, "native.sqlite3"), "utf8")).toBe("not verified");
    });

    it("refuses to replace a missing owner after a retained rollback", async () => {
      const { manager, paths, root } = await fixture();
      paths.dataDir = join(root, "core");
      const archive = paths.dataDir + ".retired";
      await mkdir(archive);
      await writeFile(join(archive, "proof"), "retained");
      await expect(manager.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_database_incompatible" },
      });
      await expect(stat(paths.dataDir)).rejects.toMatchObject({ code: "ENOENT" });
      expect(await readFile(join(archive, "proof"), "utf8")).toBe("retained");
    });

    it("does not interpret or change obsolete SDK files when reopening a native profile", async () => {
      const { manager, paths, log } = await fixture();
      await manager.connect();
      await manager.shutdown();
      const installation = join(paths.dataDir, "provider-runtimes/sdk_invalid");
      await mkdir(installation, { recursive: true });
      const manifest = join(installation, "manifest.json");
      await writeFile(manifest, "{}");
      const other = new ServiceManager(paths, log);
      managers.push(other);
      expect((await health((await other.connect()).endpoint)).status).toBe(200);
      expect(await readFile(manifest, "utf8")).toBe("{}");
    }, 30000);

    it("cleans up a timed-out startup so the data directory can be reopened", async () => {
      const { paths, log } = await fixture();
      const manager = new ServiceManager(paths, log, 1);
      managers.push(manager);
      await expect(manager.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_timeout" },
      });
      const other = new ServiceManager(paths, log);
      managers.push(other);
      expect((await health((await other.connect()).endpoint)).status).toBe(200);
    }, 30000);

    it("inspects every bundled integration without opening a profile or claiming installed SDKs", async () => {
      const { paths } = await fixture();
      const inspected = new Set();
      for (const id of Object.keys(catalog)) {
        const result = await providerRuntime(
          paths,
          { integration_id: id, action: "inspect" },
          new AbortController().signal,
        );
        expect(result).toMatchObject({ integration_id: id, adapter: "native" });
        expect(result).not.toHaveProperty("sdk_runtime_ref");
        expect(result).not.toHaveProperty("installed");
        inspected.add(result.integration_id);
      }
      expect(inspected.size).toBe(83);
      expect(await stat(paths.dataDir).catch(() => null)).toBeNull();
    }, 60000);
  },
);
