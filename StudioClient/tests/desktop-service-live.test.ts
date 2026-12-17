import { randomUUID } from "node:crypto";
import {
  mkdtemp,
  mkdir,
  readFile,
  readdir,
  rm,
  stat,
  writeFile,
} from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { afterEach, describe, expect, it } from "vitest";
import { ServiceManager } from "../desktop/service/manager";
import { DiagnosticLog } from "../desktop/main/diagnostics";
import { CoreClient } from "../desktop/transport/http";
import type { ServicePaths } from "../desktop/service/paths";
import { providerRuntime } from "../desktop/service/provider-runtime";
import catalog from "../src/contracts/provider-support.json";

const managers: ServiceManager[] = [];
const roots: string[] = [];
afterEach(async () => {
  for (const manager of managers.splice(0).reverse()) await manager.shutdown();
  for (const root of roots.splice(0))
    await rm(root, { recursive: true, force: true });
});
async function fixture() {
  const root = await mkdtemp(join(tmpdir(), "studio-live-"));
  roots.push(root);
  const paths: ServicePaths = {
    runtime: resolve("desktop-resources/core-runtime"),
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
      expect((await stat(join(paths.dataDir, "zeek.db"))).isFile()).toBe(true);
    }, 60000);

    it("does not stop an external service or create its own service data directory", async () => {
      const owner = await fixture();
      const current = await owner.manager.connect();
      const external = await fixture();
      const info = await external.manager.connect(current.endpoint, "external");
      expect(info.data_dir).toBeNull();
      expect(
        external.manager.runtimePaths.bind(external.manager, info.endpoint),
      ).toThrow("external service CLI");
      await external.manager.shutdown();
      expect((await health(current.endpoint)).status).toBe(200);
      expect(await stat(external.paths.dataDir).catch(() => null)).toBeNull();
    }, 30000);

    it("reports a missing service debugger without switching the user's saved external connection", async () => {
      const { root, paths, log } = await fixture();
      const saved = JSON.stringify({
        mode: "external",
        endpoint: "http://127.0.0.1:8766",
      });
      await writeFile(paths.configPath, saved);
      const debug = new ServiceManager(
        paths,
        log,
        60000,
        join(root, "missing-debugpy"),
      );
      managers.push(debug);
      await expect(debug.connect()).rejects.toMatchObject({
        detail: {
          code: "sidecar_exited",
          message: expect.stringContaining("Python debugger"),
        },
      });
      expect(await readFile(paths.configPath, "utf8")).toBe(saved);
    }, 30000);

    it("reports an occupied directory without stopping or modifying the existing owner", async () => {
      const { manager, paths, log } = await fixture();
      const current = await manager.connect();
      const other = new ServiceManager(paths, log);
      managers.push(other);
      await expect(other.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_exited" },
      });
      expect((await health(current.endpoint)).status).toBe(200);
    }, 30000);

    it("preserves incompatible database bytes and reports the actual reason", async () => {
      const { manager, paths } = await fixture();
      await mkdir(paths.dataDir);
      const database = join(paths.dataDir, "zeek.db");
      await promisify(execFile)(
        join(paths.runtime, "python.exe"),
        [
          "-I",
          "-c",
          "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('CREATE TABLE preserved (value TEXT)'); c.execute(\"INSERT INTO preserved VALUES ('keep data')\"); c.commit(); c.close()",
          database,
        ],
        { windowsHide: true },
      );
      const original = await readFile(database);
      await expect(manager.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_database_incompatible" },
      });
      expect(await readFile(database)).toEqual(original);
    }, 30000);

    it("keeps the original when the upgrade detects an unexpected checkpoint schema", async () => {
      const { manager, paths, log } = await fixture();
      await manager.connect();
      await manager.shutdown();
      const database = join(paths.dataDir, "zeek.db");
      await promisify(execFile)(
        join(paths.runtime, "python.exe"),
        ["-I", "-c", [
          "import sqlite3, sys",
          "with sqlite3.connect(sys.argv[1]) as c:",
          "    c.execute('ALTER TABLE writes ADD COLUMN unexpected TEXT')",
          "    c.execute(\"UPDATE zeek_schema_version SET version_num='current-25'\")",
        ].join("\n"), database],
        { windowsHide: true },
      );
      const original = await readFile(database);
      const next = new ServiceManager(paths, log);
      managers.push(next);
      await expect(next.connect()).rejects.toMatchObject({
        detail: {
          code: "sidecar_database_upgrade_failed",
          details: { log_path: paths.logPath, maintenance_command: expect.stringMatching(/ upgrade$/) },
        },
      });
      expect(await readFile(database)).toEqual(original);
    }, 30000);

    it.each(["current-25", "current-15", "current-14", "current-13", "current-12", "current-11", "current-10"])(
      "opens %s automatically when upgrade is supported and leaves compaction manual",
      async (revision) => {
        const { manager, paths, log } = await fixture();
        paths.dataDir = join(paths.dataDir, "Operator's profile");
        const python = join(paths.runtime, "python.exe");
        const database = join(paths.dataDir, "zeek.db");
        await manager.connect();
        await manager.shutdown();
        const previous = [
          "import json, sqlite3, sys",
          "with sqlite3.connect(sys.argv[1]) as c:",
          "    c.execute('ALTER TABLE writes DROP COLUMN task_path')",
          "    framework = {'langgraph': '1.2.14', 'langgraph-checkpoint': '4.2.0', 'langgraph-checkpoint-sqlite': '3.1.1'}",
          "    c.execute(\"UPDATE zeek_service_meta SET value_json=? WHERE key='framework_versions'\", (json.dumps(framework),))",
          "    c.execute('UPDATE zeek_schema_version SET version_num=?', (sys.argv[2],))",
          "    if sys.argv[2] == 'current-25':",
          "        c.commit()",
          "        sys.exit(0)",
          "    for table in ('workspace_profile_checks', 'workspace_purpose_decisions', 'workspace_purpose_claims',",
          "                  'workspace_aliases', 'hyper_conversation_turns', 'hyper_conversation_objectives',",
          "                  'hyper_conversations', 'hyper_context_sources', 'hyper_context_decisions', 'hyper_run_grants',",
          "                  'hyper_workspace_reports', 'hyper_inquiries', 'hyper_setting_changes'):",
          "        c.execute('DROP TABLE zeek_' + table)",
          "    for name in ('ix_zeek_memory_owner', 'ix_zeek_workspaces_live_label'):",
          "        c.execute('DROP INDEX ' + name)",
          "    for col in ('purpose_revision', 'display_name_key', 'description', 'aliases', 'profile_modified_at',",
          "                'directory_edits', 'location_epoch'):",
          "        c.execute('ALTER TABLE zeek_workspaces DROP COLUMN ' + col)",
          "    for col in ('alias_cutoff', 'profile_edit'):",
          "        c.execute('ALTER TABLE zeek_hyper_inputs DROP COLUMN ' + col)",
          "    names = c.execute(\"SELECT name FROM sqlite_master WHERE type='table' AND name GLOB 'zeek_hyper_*'\").fetchall()",
          "    for (name,) in names:",
          "        handoff = name in ('zeek_hyper_file_rules', 'zeek_hyper_output_publications',",
          "            'zeek_hyper_granted_outputs', 'zeek_hyper_handoff_reads', 'zeek_hyper_publication_sources')",
          "        plan = sys.argv[2] not in ('current-14','current-15') and name in ('zeek_hyper_plan_edges','zeek_hyper_plan_outcomes')",
          "        resolution = sys.argv[2] == 'current-12' and name == 'zeek_hyper_target_resolutions'",
          "        if (sys.argv[2] in ('current-10','current-11') or name == 'zeek_hyper_source_spans'",
          "            or (handoff and sys.argv[2] != 'current-15') or plan or resolution):",
          "            c.execute('DROP TABLE \"' + name + '\"')",
          "    if sys.argv[2] == 'current-10':",
          "        triggers = c.execute(\"SELECT name FROM sqlite_master WHERE type='trigger'\").fetchall()",
          "        for (name,) in triggers:",
          "            if name.startswith(('checkpoint_', 'zeek_checkpoints_', 'zeek_writes_')):",
          "                c.execute('DROP TRIGGER \"' + name + '\"')",
          "        for part in ('parts','chunks','payloads'):",
          "            c.execute('DROP TABLE zeek_checkpoint_' + part)",
        ].join("\n");
        await promisify(execFile)(
          python,
          ["-I", "-c", previous, database, revision],
          {
            windowsHide: true,
          },
        );
        const original = await readFile(database);
        const next = new ServiceManager(paths, log);
        managers.push(next);
        if (revision === "current-10") {
          await expect(next.connect()).rejects.toMatchObject({
            detail: {
              code: "sidecar_database_compaction_required",
              details: {
                data_dir: paths.dataDir,
                maintenance_command: expect.stringContaining("Operator''s profile' compact"),
              },
            },
          });
          expect(await readFile(database)).toEqual(original);
          const result = await promisify(execFile)(
            python,
            ["-I", "-m", "zeekagent", "database", "--data-dir", paths.dataDir, "compact"],
            { windowsHide: true },
          );
          expect(JSON.parse(result.stdout)).toMatchObject({
            source_revision: revision,
            target_revision: "current-26",
            verified_payloads: expect.any(Number),
          });
        }
        next.preconnect();
        const [reopened, concurrent] = await Promise.all([next.connect(), next.connect()]);
        expect(concurrent.endpoint).toBe(reopened.endpoint);
        const backups = (await readdir(paths.dataDir)).filter((name) => name.startsWith("rescue_"));
        expect(backups).toHaveLength(1);
        expect(await readFile(join(paths.dataDir, backups[0], "zeek.db"))).toEqual(original);
        const state = await new CoreClient(reopened.endpoint).request(
          {
            request_id: randomUUID(),
            operation: "getHyperAgent",
            path: {},
            query: {},
            headers: {},
          },
          new AbortController().signal,
        );
        expect(state.status).toBe(200);
        expect(state.data).toMatchObject({
          database_epoch: expect.any(String),
          dispatch_enabled: false,
        });
      },
      60000,
    );

    it("reports an invalid SDK installation before opening the database and preserves its files", async () => {
      const { manager, paths } = await fixture();
      const installation = join(paths.dataDir, "provider-runtimes/sdk_invalid");
      await mkdir(installation, { recursive: true });
      const manifest = join(installation, "manifest.json");
      await writeFile(manifest, "{}");
      await expect(manager.connect()).rejects.toMatchObject({
        detail: { code: "sidecar_sdk_unavailable" },
      });
      expect(await readFile(manifest, "utf8")).toBe("{}");
      expect(
        await stat(join(paths.dataDir, "zeek.db")).catch(() => null),
      ).toBeNull();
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

    it("inspects every Windows SDK identity without claiming that it is installed", async () => {
      const { paths } = await fixture();
      await mkdir(paths.dataDir);
      const inspected = new Set();
      for (const [id, entry] of Object.entries(
        catalog as Record<string, { sdkPlatforms: string[] }>,
      )) {
        if (!entry.sdkPlatforms.includes("win32-amd64")) continue;
        const result = await providerRuntime(
          paths,
          { integration_id: id, action: "inspect" },
          new AbortController().signal,
        );
        expect(result).toMatchObject({ integration_id: id, installed: false });
        expect(result.sdk_runtime_ref).toBeNull();
        expect(Number(result.packages)).toBe(0);
        inspected.add(result.integration_id);
      }
      expect(inspected.size).toBe(82);
    }, 60000);

    it.runIf(process.env.STUDIO_INSTALL_SDK === "1")(
      "installs a bundled SDK and reuses its verified runtime identity",
      async () => {
        const { paths } = await fixture();
        await mkdir(paths.dataDir);
        const input = {
          integration_id: "chatopenai",
          action: "install" as const,
        };
        const installed = await providerRuntime(
          paths,
          input,
          new AbortController().signal,
        );
        expect(installed.installed).toBe(true);
        const inspected = await providerRuntime(
          paths,
          { ...input, action: "inspect" },
          new AbortController().signal,
        );
        expect(inspected).toMatchObject({
          installed: true,
          sdk_runtime_ref: installed.sdk_runtime_ref,
        });
        expect(Number(inspected.packages)).toBeGreaterThan(10);
      },
      700000,
    );
  },
);
