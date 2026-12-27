// Generate a stopped legacy profile offline, then use only the packaged
// maintenance tool, the real Studio host and the supervised server.
import { execFile } from "node:child_process";
import { randomUUID } from "node:crypto";
import { copyFile, mkdir, readFile, rename, rm, stat } from "node:fs/promises";
import { basename, dirname, join } from "node:path";
import { promisify } from "node:util";
import { expect, it } from "vitest";
import { DiagnosticLog } from "../../apps/desktop/main/diagnostics";
import { bundledRuntime } from "../../apps/desktop/runtime/bundled";
import { ServiceManager } from "../../apps/desktop/service/manager";
import { servicePaths } from "../../apps/desktop/service/paths";
import { CoreClient } from "../../apps/desktop/transport/http";
import type { ServiceRequest } from "../../packages/client-sdk/protocol";
import { desktopFixture, nativeRuntime } from "./helpers/native-runtime";

const execute = promisify(execFile);

async function inspect(endpoint: string) {
  const client = new CoreClient(endpoint);
  async function list(operation: ServiceRequest["operation"], path: Record<string, string> = {}) {
    const reply = await client.request(
      { request_id: randomUUID(), operation, path, query: {}, headers: {} },
      new AbortController().signal,
    );
    expect(reply.status).toBe(200);
    return (reply.data as { items: Array<{ id: string }> }).items;
  }
  const workspaces = await list("listWorkspaces");
  const sessions = await list("listSessions");
  expect(workspaces).toHaveLength(1);
  expect(sessions).toHaveLength(1);
  const sessionPath = { session_id: sessions[0].id };
  const messages = await list("listMessages", sessionPath);
  const checkpoints = await list("listCheckpoints", sessionPath);
  expect(messages.length).toBeGreaterThan(0);
  expect(checkpoints.length).toBeGreaterThan(0);
  return { workspace: workspaces[0].id, session: sessions[0].id, checkpoint: checkpoints[0].id };
}

it.runIf(process.platform === "win32" && process.env.STUDIO_LIVE_RUNTIME === "1" &&
  process.env.STUDIO_LEGACY_FIXTURES === "1")(
  "opens the old Studio entry on its verified profile and permits clean application updates after completion",
  async () => {
    const root = await desktopFixture("studio-switch");
    const profile = join(root, "original");
    const paths = servicePaths({
      packaged: false, localData: root, config: root, profile, resources: dirname(nativeRuntime),
    });
    paths.runtime = nativeRuntime;
    const current = bundledRuntime(nativeRuntime);
    const target = paths.dataDir + ".native";
    const legacy = join(profile, "prior-writer.exe");
    const options = { windowsHide: true, timeout: 60000, maxBuffer: 2 * 1024 * 1024 } as const;
    const migration = async (...args: string[]) => {
      const result = await execute(current.migrate, [...args, "--target", target], options);
      return JSON.parse(result.stdout);
    };
    const open = async (runtime: string) => {
      const owner = new ServiceManager({ ...paths, runtime }, new DiagnosticLog(paths.diagnosticPath));
      try {
        const connected = await owner.connect();
        expect(connected.data_dir).toBe(target);
        expect(owner.runtimePaths(connected.endpoint).dataDir).toBe(target);
        return await inspect(connected.endpoint);
      } finally {
        await owner.shutdown();
      }
    };
    try {
      await execute(process.execPath, [
        "tests/compatibility/rust_history/fixture.mjs", profile, "cutover", current.migrate,
      ], options);
      await rename(join(profile, "profile"), paths.dataDir);
      const imported = await migration("import", "--package", join(profile, "package"), "--manifest-sha256",
        (await readFile(join(profile, "transfer.sha256"), "utf8")).trim());
      expect(imported.stage).toBe("review");
      const prepared = await migration(
        "cutover-prepare", "--source", paths.dataDir, "--backup-copy", join(profile, "cold.db"),
        "--legacy-program", legacy, "--service-program", current.server,
        "--review-sha256", imported.review_sha256, "--operator", "studio_fixture",
      );
      const command = (name: string) => migration(name, "--binding-sha256", prepared.binding_sha256);
      expect((await command("cutover-verify")).stage).toBe("verified");
      expect((await command("cutover-activate")).stage).toBe("active");
      const original = await open(nativeRuntime);
      const updated = join(root, "updated", "core-runtime");
      await mkdir(updated, { recursive: true });
      for (const file of Object.values(current)) await copyFile(file, join(updated, basename(file)));
      await expect(open(updated)).rejects.toMatchObject({ detail: { code: "sidecar_database_incompatible" } });
      expect((await command("cutover-complete")).rollback_barrier).toBe(true);
      expect(await open(updated)).toEqual(original);
      await expect(stat(join(paths.dataDir, "native.sqlite3"))).rejects.toMatchObject({ code: "ENOENT" });
      expect(await readFile(join(paths.dataDir, "zeek.db"))).toEqual(await readFile(join(profile, "cold.db")));
    } finally {
      await rm(root, { recursive: true, force: true, maxRetries: 5 });
    }
  },
  120000,
);
