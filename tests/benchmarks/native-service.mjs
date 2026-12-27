// Private native service, checked loopback client and owned Electron job for Windows trials.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { randomBytes, randomUUID } from "node:crypto";
import { existsSync, writeFileSync } from "node:fs";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as sleep } from "node:timers/promises";
import { build } from "esbuild";
import { runtime } from "../../evals/runners/runtime.mjs";
import { complete, serviceCounters } from "./measurements.mjs";
import { processSnapshot } from "./replay.mjs";

export const repo = resolve(import.meta.dirname, "../..");
export const electron = join(repo, "node_modules/electron/dist/electron.exe");
export const coordinator = "/hyperagent";
export const modelName = "controlled/fixture";

export function environment() {
  const keys = new Set([
    "APPDATA",
    "COMSPEC",
    "HOMEDRIVE",
    "HOMEPATH",
    "LOCALAPPDATA",
    "PATH",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMDATA",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "WINDIR",
    "USERNAME",
    "USERDOMAIN",
    "GIT_CEILING_DIRECTORIES",
  ]);
  return Object.fromEntries(Object.entries(process.env).filter(([name]) => keys.has(name.toUpperCase())));
}

export class Client {
  constructor(endpoint) {
    assert.match(endpoint, /^http:\/\/127\.0\.0\.1:\d+\/?$/, "Expected the private loopback service");
    this.endpoint = new URL(endpoint).origin;
  }

  async fetch(path, { method = "GET", body, id, etag, status = 200, signal } = {}) {
    assert.ok(path.startsWith("/"));
    const timeout = AbortSignal.timeout(8000);
    const response = await fetch(this.endpoint + "/api/v1" + path, {
      method,
      redirect: "error",
      signal: signal ? AbortSignal.any([timeout, signal]) : timeout,
      headers: {
        ...(id ? { "Idempotency-Key": id } : {}),
        ...(etag ? { "If-Match": etag } : {}),
        ...(body ? { "Content-Type": "application/json" } : {}),
      },
      ...(body ? { body: JSON.stringify(body) } : {}),
    });
    if (![status].flat().includes(response.status)) {
      await response.body?.cancel();
      throw new Error(method + " " + path.split("?")[0] + " failed with " + response.status);
    }
    return response;
  }

  async get(path, options) {
    return (await this.fetch(path, options)).json();
  }

  post(path, body, id = randomUUID(), status = 202, options) {
    return this.get(path, { method: "POST", body, id, status, ...options });
  }

  async patch(path, updates, { hyper = false, before } = {}) {
    const current = await this.fetch(path);
    const state = await current.json();
    before?.(state);
    const body = hyper ? { ...updates, database_epoch: state.database_epoch } : updates;
    const etag = current.headers.get("etag");
    assert.ok(etag);
    return this.get(path, { method: "PATCH", body, id: randomUUID(), etag });
  }

  async enable(slots, model) {
    const settings = await this.patch(
      coordinator,
      {
        enabled: true,
        dispatch_enabled: true,
        max_active_work_items: slots,
        ...(model ? { coordinator_model_ref: model } : {}),
      },
      { hyper: true },
    );
    assert.equal(settings.dispatch_enabled, true);
    assert.equal(settings.max_active_work_items, slots);
    return settings.database_epoch;
  }

  async capacity(options) {
    return (await this.get(coordinator, options)).capacity;
  }

  async tasks(id, options) {
    return (await this.get(coordinator + "/tasks?objective_id=" + encodeURIComponent(id), options)).items;
  }
}

function processLines(program, args, env) {
  const child = spawn(program, args, { windowsHide: true, cwd: repo, env, stdio: ["pipe", "pipe", "inherit"] });
  const reader = createInterface({ input: child.stdout, crlfDelay: Infinity })[Symbol.asyncIterator]();
  const exit = new Promise((resolve) => {
    child.on("exit", (code, signal) => resolve({ code, signal }));
    child.on("error", (error) => resolve({ code: -1, error }));
  });
  let stdinError;
  child.stdin.on("error", (error) => {
    stdinError = error;
  });
  const send = (data) => {
    if (stdinError) throw stdinError;
    child.stdin.write(data + "\n");
  };
  const receive = async (timeout = 15_000) => {
    const control = new AbortController();
    try {
      const entry = await Promise.race([reader.next(), sleep(timeout, null, { signal: control.signal })]);
      assert.ok(entry && !entry.done && entry.value.length < 8192, "Missing or oversized control frame");
      return entry.value;
    } finally {
      control.abort();
    }
  };
  return {
    pid: child.pid,
    send,
    receive,
    exit,
    kill: () => child.kill(),
    get exited() {
      return child.exitCode !== null || child.signalCode !== null;
    },
  };
}

function tagged(line, tag) {
  assert.ok(line.startsWith(tag + " "), "Invalid native control frame");
  return JSON.parse(line.slice(tag.length + 1));
}

export async function startService(directory, { measure = false, testProxy } = {}) {
  const nonce = randomBytes(16).toString("hex");
  const secret = randomBytes(32).toString("hex");
  const env = { ...environment(), ZEEK_USER_HOME: join(directory, "test-home") };
  if (testProxy) {
    assert.match(testProxy.endpoint, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
    env.ALL_PROXY = new URL(testProxy.endpoint).origin;
    if (testProxy.invalidBypass) env.NO_PROXY = "invalid/exception";
  }
  const child = processLines(
    join(runtime, "zeekagent-server.exe"),
    ["--data-dir", directory, "--port", "0", "--nonce", nonce, ...(measure ? ["--measure"] : [])],
    env,
  );
  try {
    child.send("browser_pair " + secret);
    const details = tagged(await child.receive(), "STUDIO_CORE_READY");
    assert.equal(details.nonce, nonce);
    assert.equal(details.pid, child.pid);
    return {
      client: new Client(details.endpoint),
      pid: child.pid,
      secret,
      stop: () => complete(child, () => child.send("shutdown"), 10_000),
      async sample() {
        assert.ok(measure);
        child.send("sample");
        return serviceCounters(tagged(await child.receive(), "STUDIO_CORE_SAMPLE"));
      },
    };
  } catch (error) {
    child.kill();
    await child.exit;
    throw error;
  }
}

export async function withService(directory, run, options) {
  const service = await startService(directory, options);
  try {
    return await run(service.client, service);
  } finally {
    await service.stop();
  }
}

export function registerProvider(client, endpoint, name = "controlled") {
  assert.match(endpoint, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
  return client.post(
    "/providers",
    {
      definition: {
        name,
        protocol: "openai_chat",
        base_url: endpoint,
        model_profiles: [
          {
            name: "fixture",
            context_window_tokens: 1_050_000,
            max_output_tokens: 128_000,
            vision: false,
            tool_calling: true,
            structured_output: false,
          },
        ],
      },
      enabled: true,
      write_scope: { scope: "user" },
    },
    randomUUID(),
    201,
  );
}

export function initialize(directory, endpoint, slots) {
  return withService(directory, async (client) => {
    await registerProvider(client, endpoint);
    await client.patch(
      "/service/settings",
      {
        default_model_ref: modelName,
        limits: { concurrent_runs: slots },
      },
      {
        before: (state) => assert.equal(state.limits.concurrent_model_requests, 10),
      },
    );
  });
}

export async function startJob(observer, args, env, input = "") {
  const child = processLines(observer, [electron, ...args], { ...environment(), ...env });
  child.send(input);
  try {
    const ready = await child.receive();
    assert.match(ready, /^ready \d+$/);
    child.browserPid = Number(ready.slice(6));
    return child;
  } catch (error) {
    child.kill();
    await child.exit;
    throw error;
  }
}

async function snapshot(host, service, detailed = false) {
  const deadline = performance.now() + 3000;
  while (true) {
    const remaining = Math.floor(deadline - performance.now());
    assert.ok(remaining > 0, "The paired browser membership did not stabilize");
    host.send([service.pid, process.pid, Number(detailed)].join(" "));
    const point = processSnapshot(await host.receive(remaining), service.pid, host.browserPid, detailed);
    if (point || !detailed) return point;
    // A renderer may finish between two membership samples. Keep the same three-second deadline.
    await sleep(15);
  }
}

export async function paired(profile, root, observer, run, { observe = false } = {}) {
  await mkdir(root);
  const helper = join(root, "browser.cjs");
  await build({
    entryPoints: [join(repo, "tests/client/helpers/browser-host-entry.ts")],
    outfile: helper,
    bundle: true,
    platform: "node",
    format: "cjs",
    external: ["electron"],
  });
  return withService(
    profile,
    async (client, service) => {
      await writeFile(join(root, "endpoint.json"), new URL(client.endpoint).port);
      const host = await startJob(
        observer,
        [
          helper,
          root,
          join(runtime, "browser_sdk"),
          "--background-replay",
          "--isolated-pages",
          ...(observe ? ["--observe-resources"] : []),
        ],
        { ZEEK_HYPER_SATURATION: "1", ZEEK_TEST_NATIVE_BROWSER: runtime },
        service.secret,
      );
      let result;
      try {
        const started = performance.now();
        while (!existsSync(join(root, "browser-ready"))) {
          assert.ok(!host.exited && performance.now() - started < 15_000, "Browser unavailable");
          await sleep(40);
        }
        result = await run(client, service, (detailed) => snapshot(host, service, detailed));
      } finally {
        await complete(host, () => writeFileSync(join(root, "result.json"), "[]"), 12_000);
      }
      const cleanup = JSON.parse(await readFile(join(root, "cleanup.json"), "utf8"));
      assert.equal(cleanup.remaining, 0);
      assert.equal(cleanup.studioAlive, true);
      assert.ok(cleanup.metrics.samples > 0);
      if (observe) {
        const released = JSON.parse(await readFile(join(root, "before-shutdown.json"), "utf8"));
        assert.equal(released.executions, 0);
        assert.equal(released.extraPages, 0);
        assert.equal(released.retainedOwners, 0);
      }
      return { ...result, desktop: cleanup.metrics };
    },
    { measure: true },
  );
}
