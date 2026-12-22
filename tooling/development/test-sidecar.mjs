import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { layout } from "../layout.mjs";
import { verifyRuntime } from "../packaging/native-runtime.mjs";

const { repository, artifacts } = layout();
const runtime = resolve(repository, "desktop-resources/core-runtime");
const receipt = JSON.parse(readFileSync(join(runtime, "studio-runtime.json"), "utf8"));
assert.match(receipt.sourceHash, /^[a-f0-9]{64}$/);
assert.ok(verifyRuntime(runtime, receipt.sourceHash), "Run npm run prepare:sidecar first.");
const home = join(artifacts, "studio-client/tmp");
mkdirSync(home, { recursive: true });
const temp = mkdtempSync(join(home, "native-sidecar-"));
const profile = join(temp, "profile");
const workspace = join(temp, "empty project");
const env = { ...process.env, PATH: join(process.env.SystemRoot, "System32") };
for (const key of Object.keys(env)) {
  if (/^(?:PYTHON|UV_|VIRTUAL_ENV|CONDA_|ZEEK_|STUDIO_)/i.test(key)) delete env[key];
}
const options = { cwd: temp, env, windowsHide: true };

function cli(endpoint, command) {
  const result = spawnSync(join(runtime, "zeekagent.exe"), ["--endpoint", endpoint.host, command], {
    ...options, encoding: "utf8", timeout: 10_000,
  });
  if (result.error) throw result.error;
  assert.equal(result.status, 0, result.stderr);
  return JSON.parse(result.stdout);
}

async function withService(verify) {
  const nonce = randomUUID();
  const owner = spawn(
    join(runtime, "zeekagent-supervisor.exe"),
    ["service", "--data-dir", profile, "--nonce", nonce],
    { ...options, stdio: ["pipe", "pipe", "inherit"] },
  );
  const stopped = new Promise((done) => {
    owner.once("error", done);
    owner.once("exit", done);
  });
  const lines = createInterface({ input: owner.stdout, crlfDelay: Infinity });
  const records = lines[Symbol.asyncIterator]();
  async function read(tag) {
    const line = (await records.next()).value;
    assert.ok(line?.startsWith(tag + " "), "Missing supervisor notification " + tag);
    const record = JSON.parse(line.slice(tag.length + 1));
    assert.equal(record.nonce, nonce);
    return record;
  }
  const deadline = setTimeout(() => owner.kill(), 60_000);
  let verified = false;
  try {
    owner.stdin.on("error", () => {});
    owner.stdin.write("browser_pair " + randomBytes(32).toString("hex") + "\n");
    const started = await read("STUDIO_CHILD_STARTED");
    const ready = await read("STUDIO_CORE_READY");
    clearTimeout(deadline);
    assert.ok(Number.isInteger(started.pid) && started.pid > 0);
    assert.equal(ready.pid, started.pid);
    assert.match(ready.endpoint, /^http:\/\/127\.0\.0\.1:[1-9]\d{0,4}\/?$/);
    const endpoint = new URL(ready.endpoint);
    const health = cli(endpoint, "health");
    assert.equal(health.status, "ok");
    assert.equal(health.storage, "ready");
    await verify(endpoint);
    verified = true;
  } finally {
    clearTimeout(deadline);
    owner.stdin.end("shutdown\n");
    const abort = setTimeout(() => owner.kill(), 22_000);
    const status = await stopped;
    clearTimeout(abort);
    lines.close();
    if (verified) assert.equal(status, 0, "Supervisor failed to close cleanly.");
  }
}

try {
  mkdirSync(profile);
  mkdirSync(workspace);
  let id;
  await withService(async (endpoint) => {
    assert.equal(cli(endpoint, "workspaces").items.length, 0);
    const result = await fetch(new URL("/api/v1/workspaces", endpoint), {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(5_000),
      headers: { "Idempotency-Key": randomUUID(), "Content-Type": "application/json" },
      body: JSON.stringify({ root_path: workspace }),
    });
    assert.equal(result.status, 201);
    id = (await result.json()).id;
    assert.ok(id);
  });
  await withService(async (endpoint) => {
    assert.deepEqual(cli(endpoint, "workspaces").items.map((item) => item.id), [id]);
    assert.deepEqual(cli(endpoint, "sessions").items, []);
  });
  console.log("Native service and CLI verified across clean shutdown and restart.");
} finally {
  rmSync(temp, { recursive: true, force: true, maxRetries: 3 });
}
