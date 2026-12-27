import { randomUUID, createHash } from "node:crypto";
import {
  mkdtemp,
  readdir,
  readFile,
  realpath,
  rm,
  mkdir,
  writeFile,
  symlink,
} from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { afterEach, expect, it, vi } from "vitest";
import {
  diagnosticOperation,
  validateCall,
  trustedAppUrl,
  externalUrl,
} from "../../apps/desktop/ipc/validation";
import { ActivityRegistry } from "../../apps/desktop/ipc/activity";
import { resourcePath } from "../../apps/desktop/main/resources";
import { DiagnosticLog } from "../../apps/desktop/main/diagnostics";
import { servicePaths } from "../../apps/desktop/service/paths";
import { readTransferredState } from "../../apps/desktop/main/state-transfer";
import {
  providerRuntime,
  validateRuntimeRequest,
  validateRuntimeResult,
} from "../../apps/desktop/service/provider-runtime";
import catalog from "../../packages/client-sdk/generated/provider-support.json";

const roots: string[] = [];
afterEach(async () => {
  for (const root of roots.splice(0))
    await rm(root, { recursive: true, force: true });
});
async function directory() {
  const root = await realpath(await mkdtemp(join(tmpdir(), "studio-boundary-")));
  roots.push(root);
  return root;
}
const call = (method: string, args = {}) => ({
  version: 1,
  id: randomUUID(),
  method,
  args,
});

it("labels service failures only with a public operation name", () => {
  const service = (operation: unknown) => call("service", { request: { operation, path: { session_id: "private" } } });
  expect(diagnosticOperation(service("getSession"))).toBe("getSession");
  expect(diagnosticOperation(service("private input"))).toBeUndefined();
  expect(diagnosticOperation(call("sdk", { request: { operation: "getSession" } }))).toBeUndefined();
  expect(diagnosticOperation(undefined)).toBeUndefined();
});

it("records a shutdown stage duration while preserving its original failure", async () => {
  const root = await directory();
  const path = join(root, "desktop.log");
  const log = new DiagnosticLog(path);
  const failure = new Error("The service could not stop.");
  await expect(log.measure("desktop_shutdown_service", async () => {
    throw failure;
  })).rejects.toBe(failure);
  await log.flush();
  const event = JSON.parse((await readFile(path, "utf8")).trim());
  expect(event.event).toBe("desktop_shutdown_service");
  expect(event.fields.elapsed_ms).toBeGreaterThanOrEqual(0);
});

it("admits only named desktop operations and rejects protocol or argument drift", () => {
  expect(validateCall(call("directory")).method).toBe("directory");
  for (const value of [
    call("exec", { command: "anything" }),
    call("directory", { path: "C:/private" }),
    { ...call("directory"), version: 2 },
    call("window", { action: "executeJavaScript" }),
    call("connection", { mode: "remote" }),
  ])
    expect(() => validateCall(value)).toThrow();
});

it("rejects mismatched IPC and service identities before any request", () => {
  expect(() =>
    validateCall(
      call("service", {
        request: { request_id: randomUUID(), operation: "getHealth" },
      }),
    ),
  ).toThrow("identity");
});

it.each([
  ["method", { ...call("directory"), method: ["directory"] }],
  ["connection mode", call("connection", { mode: ["managed"] })],
  ["browser action", call("browser", { action: ["state"] })],
  ["window action", call("window", { action: ["close"] })],
  ["diagnostic source", call("diagnostic", { source: ["react"], category: "Error", stack: "" })],
])("requires a literal string for the IPC %s", (_field, input) => {
  expect(() => validateCall(input)).toThrow();
});

it("only recognizes the packaged application or explicitly enabled dev origin", () => {
  expect(trustedAppUrl("studio://app/")).toBe(true);
  expect(trustedAppUrl("http://localhost:1420/", true)).toBe(true);
  for (const url of [
    "http://localhost:1420/",
    "file:///app/index.html",
    "studio://app.evil/",
    "studio://user:pass@app/",
    "https://example.com",
  ])
    expect(trustedAppUrl(url)).toBe(false);
});

it("refuses executable, local-file and credential-bearing external links", () => {
  expect(externalUrl("https://example.com/oauth?state=s")).toBe(
    "https://example.com/oauth?state=s",
  );
  for (const url of [
    "file:///C:/private.txt",
    "javascript:alert(1)",
    "https://user:pass@example.com/",
  ])
    expect(() => externalUrl(url)).toThrow();
});

it("cancels old requests on lifecycle changes and never confuses concurrent identities", async () => {
  const registry = new ActivityRegistry();
  const first = randomUUID();
  const second = randomUUID();
  const a = registry.begin(first);
  const b = registry.begin(second);
  expect(() => registry.begin(first)).toThrow("already active");
  registry.cancel(first);
  expect(a.controller.signal.aborted).toBe(true);
  expect(b.controller.signal.aborted).toBe(false);
  registry.reset();
  expect(b.controller.signal.aborted).toBe(true);
  expect(registry.epoch).toBeGreaterThan(a.epoch);
  registry.finish(first, a.controller);
  const replacement = registry.begin(first);
  registry.finish(first, a.controller);
  expect(() => registry.begin(first)).toThrow("already active");
  registry.finish(first, replacement.controller);
  expect(await registry.run(first, async () => "finished")).toBe("finished");
});

it("restricts resource resolution to actual packaged files including junction targets", async () => {
  const root = await directory();
  const assets = join(root, "assets");
  await mkdir(assets);
  await writeFile(join(assets, "index.html"), "app");
  await writeFile(join(root, "private.txt"), "private");
  expect(await resourcePath(assets, "studio://app/")).toBe(
    join(assets, "index.html"),
  );
  for (const url of [
    "studio://evil/",
    "studio://app/%2f..%2fprivate.txt",
    "studio://app/..%5cprivate.txt",
  ])
    await expect(resourcePath(assets, url)).rejects.toBeTruthy();
  await symlink(root, join(assets, "outside"), "junction");
  await expect(
    resourcePath(assets, "studio://app/outside/private.txt"),
  ).rejects.toThrow("outside");
});

it("rotates diagnostics without recording credentials or proxy passwords", async () => {
  const path = join(await directory(), "desktop.log");
  const log = new DiagnosticLog(path, 300);
  log.record("first", {
    api_key: "SECRET",
    nested: { proxy: "https://user:PASS@example.com" },
  });
  await log.flush();
  const first = await readFile(path, "utf8");
  expect(first).not.toContain("SECRET");
  expect(first).not.toContain("PASS");
  expect(first).toContain("[redacted]");
  log.record("second", { text: "x".repeat(200) });
  await log.flush();
  expect(await readFile(path + ".1", "utf8")).toBe(first);
  expect(await readFile(path, "utf8")).toContain("second");
});

it("preserves existing service and connection locations while separating browser storage", () => {
  const paths = servicePaths({
    localData: "C:/Local",
    config: "C:/Roaming",
    resources: "C:/Runtime",
    packaged: false,
  });
  expect(paths.dataDir).toBe(
    join("C:/Local", "dev.zeekagent.studio", "core-dev"),
  );
  expect(paths.configPath).toBe(
    join("C:/Roaming", "dev.zeekagent.studio", "connection.json"),
  );
  expect(paths.userData).toBe(
    join("C:/Local", "dev.zeekagent.studio", "electron-dev"),
  );
  expect(() =>
    servicePaths({
      localData: "C:/Local",
      config: "C:/Roaming",
      resources: "C:/Runtime",
      packaged: false,
      profile: "relative",
    }),
  ).toThrow("absolute");
});

it.each([
  { packaged: false, marker: "zeek.db", nested: false },
  { packaged: true, marker: "native.sqlite3", nested: false },
  { packaged: false, marker: "restore.pending.json", nested: false },
  { packaged: true, marker: "zeek.db-wal", nested: false },
  { packaged: false, marker: "native.sqlite3", nested: true },
])("rejects a Studio profile inside service storage before creating anything ($marker, nested=$nested)",
  async ({ packaged, marker, nested }) => {
    const root = await directory();
    const database = join(root, "selected");
    await mkdir(database);
    await writeFile(join(database, marker), "original");
    const profile = nested ? join(database, "artifacts", "new") : database;
    expect(() => servicePaths({ localData: root, config: root, resources: root, packaged, profile }))
      .toThrow(/STUDIO_PROFILE_DIR.*Studio profile root/);
    expect(await readdir(database)).toEqual([marker]);
    expect(await readFile(join(database, marker), "utf8")).toBe("original");
  },
);

it("reports a misplaced Studio profile before assigning Electron state or taking the instance lock", async () => {
  const profile = await directory();
  await writeFile(join(profile, "zeek.db"), "original");
  const app = {
    isPackaged: false,
    getPath: () => profile,
    setName: vi.fn(),
    setAppUserModelId: vi.fn(),
    setPath: vi.fn(),
    requestSingleInstanceLock: vi.fn(() => false),
    quit: vi.fn(),
    exit: vi.fn(),
  };
  const showErrorBox = vi.fn();
  vi.stubEnv("STUDIO_PROFILE_DIR", profile);
  vi.doMock("electron", () => ({
    app,
    dialog: { showErrorBox },
    protocol: { registerSchemesAsPrivileged: vi.fn() },
  }));
  try {
    await import("../../apps/desktop/main/entry");
    await vi.dynamicImportSettled();
    expect(showErrorBox).toHaveBeenCalledWith("ZeekAgent Studio", expect.stringContaining("Studio profile root"));
    expect(app.exit).toHaveBeenCalledWith(1);
    expect(app.setPath).not.toHaveBeenCalled();
    expect(app.requestSingleInstanceLock).not.toHaveBeenCalled();
    expect(await readdir(profile)).toEqual(["zeek.db"]);
  } finally {
    vi.doUnmock("electron");
    vi.unstubAllEnvs();
    vi.resetModules();
  }
});

it("rejects a file in place of a Studio profile directory", async () => {
  const root = await directory();
  const profile = join(root, "selected");
  await writeFile(profile, "original");
  expect(() => servicePaths({ localData: root, config: root, resources: root, packaged: true, profile }))
    .toThrow("STUDIO_PROFILE_DIR");
  expect(await readFile(profile, "utf8")).toBe("original");
});

it.each([false, true])("keeps a blank or paired Studio profile as the explicit root (packaged=%s)", async (packaged) => {
  const root = await directory();
  const name = packaged ? "core" : "core-dev";
  const select = (profile: string) => servicePaths({ localData: root, config: root, resources: root, packaged, profile });
  const blank = join(root, "new", "profile");
  expect(select(blank).dataDir).toBe(join(blank, name));
  expect(await readdir(root)).toEqual([]);
  await mkdir(join(root, name));
  await mkdir(join(root, name + ".native"));
  await writeFile(join(root, name, "zeek.db"), "original");
  await writeFile(join(root, name + ".native", "native.sqlite3"), "paired");
  expect(select(root).dataDir).toBe(join(root, name));
  expect(select(root).configPath).toBe(join(root, "connection.json"));
});

it("checks transferred preferences against the source digest", async () => {
  const path = join(await directory(), "state.json");
  const payload = JSON.stringify({ "zeek-studio-theme": "dark" });
  const sha256 = createHash("sha256").update(payload).digest("hex");
  await writeFile(path, JSON.stringify({ version: 1, payload, sha256 }));
  expect(await readTransferredState(path)).toEqual({
    entries: { "zeek-studio-theme": "dark" },
    identity: sha256,
  });
  await writeFile(
    path,
    JSON.stringify({
      version: 1,
      payload: payload.replace("dark", "light"),
      sha256,
    }),
  );
  await expect(readTransferredState(path)).rejects.toThrow("integrity");
});

it("cancels inspection while locating the trusted executable", async () => {
  const root = await directory();
  const paths = servicePaths({ localData: root, config: root, resources: root, packaged: true });
  await mkdir(paths.runtime);
  await writeFile(join(paths.runtime, "zeekagent.exe"), "not executable");
  const controller = new AbortController();
  const pending = providerRuntime(paths, { integration_id: "chatopenai", action: "inspect" }, controller.signal);
  controller.abort();
  await expect(pending).rejects.toMatchObject({ detail: { code: "provider_runtime_cancelled" } });
});

const inspect = { integration_id: "chatopenai", action: "inspect" as const };
it.each([
  { action: "install" },
  { action: "upgrade" },
  { proxy_env: "SYNTHETIC_PROXY" },
  { integration_id: "__proto__" },
  { integration_id: ["chatopenai"] },
  { executable: "cmd.exe" },
])("rejects untrusted adapter requests %j", (extra) => {
  expect(() => validateRuntimeRequest({ ...inspect, ...extra } as typeof inspect)).toThrow();
});

const report = {
  format: "zeek.provider-runtime/1",
  adapter: "native",
  version: "0.1.0",
  integration_id: inspect.integration_id,
  catalog_revision: catalog.chatopenai.catalogRevision,
  restricted_identities: ["azure_cli"],
  protocols: catalog.chatopenai.protocols.map((protocol) => ({ protocol, available: true, restriction: null })),
};
it("accepts an exact local adapter report with declared protocol identities", () => {
  expect(validateRuntimeResult(report, inspect)).toEqual(report);
});
it.each([
  { adapter: "sdk" },
  { installed: true },
  { integration_id: "other" },
  { catalog_revision: "stale" },
  { protocols: [report.protocols[0], report.protocols[0]] },
  { protocols: [{ ...report.protocols[0], restriction: "unavailable" }, report.protocols[1]] },
  { protocols: [{ ...report.protocols[0], available: false }, report.protocols[1]] },
  { protocols: [report.protocols[0], { ...report.protocols[1], secret: "no" }] },
])("rejects an inconsistent or unrelated runtime report %j", (patch) => {
  expect(() => validateRuntimeResult({ ...report, ...patch }, inspect)).toThrow("identity");
});
