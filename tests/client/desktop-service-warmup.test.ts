import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import { ServiceManager } from "../../apps/desktop/service/manager";
import { OwnedService } from "../../apps/desktop/service/process";
import { DiagnosticLog } from "../../apps/desktop/main/diagnostics";

const roots: string[] = [];
afterEach(async () => {
  vi.restoreAllMocks();
  for (const root of roots.splice(0))
    await rm(root, { recursive: true, force: true });
});

async function fixture() {
  const root = await mkdtemp(join(tmpdir(), "studio-warmup-"));
  roots.push(root);
  const paths = {
    runtime: root,
    dataDir: join(root, "data"),
    logPath: join(root, "core.log"),
    configPath: join(root, "connection.json"),
    diagnosticPath: join(root, "desktop.log"),
    userData: root,
  };
  return {
    manager: new ServiceManager(paths, new DiagnosticLog(paths.diagnosticPath)),
    paths,
  };
}

it("reuses the owned service prepared before the renderer asks to connect", async () => {
  const { manager } = await fixture();
  const shutdown = vi.fn().mockResolvedValue(undefined);
  const start = vi.spyOn(OwnedService, "start").mockResolvedValue({
    running: true,
    endpoint: "http://127.0.0.1:8766",
    shutdown,
  } as unknown as OwnedService);
  manager.preconnect();
  const result = await manager.connect();
  expect(result.endpoint).toBe("http://127.0.0.1:8766");
  expect(start).toHaveBeenCalledTimes(1);
  await manager.shutdown();
  expect(shutdown).toHaveBeenCalledTimes(1);
});

it("keeps a saved external connection external during startup preparation", async () => {
  const { manager, paths } = await fixture();
  const saved = { mode: "external", endpoint: "http://127.0.0.1:8767" };
  await writeFile(paths.configPath, JSON.stringify(saved));
  const start = vi.spyOn(OwnedService, "start");
  manager.preconnect();
  expect(await manager.connect()).toMatchObject(saved);
  expect(start).not.toHaveBeenCalled();
  expect(JSON.parse(await readFile(paths.configPath, "utf8"))).toEqual(saved);
  await manager.shutdown();
});

it("returns preparation failures to the renderer instead of reporting a false connection", async () => {
  const { manager } = await fixture();
  vi.spyOn(OwnedService, "start").mockRejectedValue(
    new Error("Service failed to start"),
  );
  manager.preconnect();
  await expect(manager.connect()).rejects.toThrow("Service failed to start");
  await manager.shutdown();
});

it("cancels owned startup when the window closes before renderer connection", async () => {
  const { manager } = await fixture();
  let starting!: () => void;
  const started = new Promise<void>((resolve) => {
    starting = resolve;
  });
  const aborted = vi.fn();
  const start = vi.spyOn(OwnedService, "start").mockImplementation(async (_paths, stop) => {
    starting();
    return await new Promise<OwnedService>((_resolve, reject) => {
      stop.addEventListener("abort", () => {
        aborted();
        reject(new Error("Stopped"));
      }, {
        once: true,
      });
    });
  });
  manager.preconnect();
  await started;
  await manager.shutdown();
  expect(aborted).toHaveBeenCalledOnce();
  await expect(manager.connect()).rejects.toMatchObject({ detail: { code: "studio_exiting" } });
  expect(start).toHaveBeenCalledOnce();
});

it("does not return a late managed connection during an ongoing shutdown", async () => {
  const { manager } = await fixture();
  const shutdown = vi.fn().mockResolvedValue(undefined);
  let closing!: Promise<void>;
  vi.spyOn(OwnedService, "start").mockImplementation(async () => {
    closing = manager.shutdown();
    return { running: true, endpoint: "http://127.0.0.1:8766", shutdown } as unknown as OwnedService;
  });
  await expect(manager.connect()).rejects.toMatchObject({ detail: { code: "studio_exiting" } });
  await closing;
  expect(shutdown).toHaveBeenCalledOnce();
});
