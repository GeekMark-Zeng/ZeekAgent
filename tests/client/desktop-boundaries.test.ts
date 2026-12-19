import { randomUUID, createHash } from "node:crypto";
import {
  mkdtemp,
  readFile,
  realpath,
  rm,
  mkdir,
  writeFile,
  symlink,
} from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { afterEach, expect, it } from "vitest";
import {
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

it("cancels SDK setup during runtime lookup before launching the installer", async () => {
  const root = await directory();
  const paths = servicePaths({ localData: root, config: root, resources: root, packaged: true });
  await mkdir(paths.runtime);
  await writeFile(join(paths.runtime, "studio_supervisor.py"), "");
  const controller = new AbortController();
  const pending = providerRuntime(paths, { integration_id: "chatopenai", action: "install" }, controller.signal);
  controller.abort();
  await expect(pending).rejects.toMatchObject({ detail: { code: "sdk_install_cancelled" } });
});

it("retains SDK platform, command and result-identity restrictions", () => {
  const id = Object.entries(
    catalog as Record<string, { sdkPlatforms: string[] }>,
  ).find(([, info]) => info.sdkPlatforms.includes("win32-amd64"))![0];
  const request = { integration_id: id, action: "inspect" as const };
  expect(() => validateRuntimeRequest(request)).not.toThrow();
  expect(() =>
    validateRuntimeRequest({ ...request, proxy_env: "https://secret" }),
  ).toThrow("variable name");
  expect(() =>
    validateRuntimeRequest({ ...request, integration_id: "unknown" }),
  ).toThrow("no bundled");
  expect(() =>
    validateRuntimeRequest({
      ...request,
      executable: "cmd.exe",
    } as typeof request),
  ).toThrow("declared");
  expect(() =>
    validateRuntimeResult(
      {
        integration_id: "other",
        installed: true,
        sdk_runtime_ref: "sdk_" + "a".repeat(64),
      },
      request,
    ),
  ).toThrow("identity");
  expect(
    validateRuntimeResult(
      {
        integration_id: id,
        installed: false,
        sdk_runtime_ref: "sdk_" + "a".repeat(64),
      },
      request,
    ).installed,
  ).toBe(false);
});
