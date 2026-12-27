// Run this single file with the distributed core-runtime/browser_sdk/node.exe.
// The test needs neither a repository nor npm, a compiler, Python or a model account.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes, randomUUID } from "node:crypto";
import {
  existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync,
} from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { basename, dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { setTimeout as delay } from "node:timers/promises";

assert.equal(process.platform, "win32");
const runtime = dirname(dirname(process.execPath));
assert.equal(join(runtime, "browser_sdk", "node.exe").toLowerCase(), process.execPath.toLowerCase());
const receipt = JSON.parse(readFileSync(join(runtime, "studio-runtime.json"), "utf8"));
assert.equal(receipt.target, "x86_64-pc-windows-msvc");
assert.match(receipt.sourceHash, /^[a-f0-9]{64}$/);
for (const file of ["browser_sdk/node.exe", "zeekagent.exe", "zeekagent-server.exe", "zeekagent-supervisor.exe"]) {
  const digest = createHash("sha256").update(readFileSync(join(runtime, file))).digest("hex");
  assert.equal(digest, receipt.files[file].sha256, "Package mismatch for " + file);
}
assert.ok(!existsSync(join(runtime, "python.exe")));
const home = realpathSync.native(tmpdir());
const temp = mkdtempSync(join(home, "zeekagent-portable-"));
const profile = join(temp, "profile");
const workspace = join(temp, "release policy");
const system = join(process.env.SystemRoot, "System32");
const env = {
  SystemRoot: process.env.SystemRoot,
  WINDIR: process.env.SystemRoot,
  PATH: system,
  USERPROFILE: temp,
  LOCALAPPDATA: join(temp, "Local"),
  APPDATA: join(temp, "Roaming"),
  TMP: temp,
  TEMP: temp,
};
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
    state.starts++;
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

const model = "controlled/fixture";
const policy = "A signed manifest is required.";
const request = 'Read policy.md in "' + workspace + '" and identify the required manifest, read-only.';
const state = { phase: "chat", requests: [], starts: 0, completions: 0, fetches: 0, errors: [] };

function tool(name, args) {
  return {
    role: "assistant",
    content: null,
    tool_calls: [{
      id: "local-" + state.requests.length,
      type: "function",
      function: { name, arguments: JSON.stringify(args) },
    }],
  };
}

function reply(body, url) {
  const messages = body.messages;
  const systemText = messages[0].content;
  if (systemText.includes("conversation title")) return "Local release check";
  if (body.tools?.some((t) => t.function?.name === "resolve_task_scope")) {
    return tool("resolve_task_scope", {
      action: "keep", evidence: "", write_scope: null, release_ids: [], question: "",
    });
  }
  state.requests.push(state.phase);
  const step = state.requests.filter((status) => status === state.phase).length;
  if (state.phase === "chat") return "Ready for the review.";
  if (state.phase === "ask") {
    if (step === 1) return tool("ask_user", { prompt: "Which region?" });
    assert.equal(step, 2);
    assert.match(JSON.stringify(messages.at(-1)), /Central/);
    return "Selected Central.";
  }
  if (["approve", "reject"].includes(state.phase)) {
    if (step === 1) return tool("search_tools", { query: "web_fetch", load: true });
    if (step === 2) return tool("web_fetch", { url, allow_private: true });
    assert.equal(step, 3);
    assert.equal(JSON.stringify(messages.at(-1)).includes("One approved request"), state.phase === "approve");
    return state.phase === "approve" ? "The local record was read." : "Access was refused.";
  }
  if (step === 1) {
    return JSON.stringify({
      summary: "Review the local release policy",
      proposals: [{ outcome: "Inspect the signed manifest requirement", workspace_reference: workspace }],
      dependencies: [],
      source_assignments: [{ quote: request, owner_index: 0, participant_indices: [0] }],
    });
  }
  const seen = messages.at(-1).role === "tool";
  const reviewer = systemText.includes("independent read-only verifier");
  if (!seen) return tool("read_file", { path: "policy.md" });
  assert.match(JSON.stringify(messages.at(-1)), /signed manifest/);
  if (!reviewer) return "The manifest must be signed.";
  const content = messages[1].content;
  const { assigned } = JSON.parse(typeof content === "string" ? content : content[0].text);
  assert.equal(assigned.length, 1);
  assert.equal(assigned[0].requirement, request);
  return tool("submit_verification", { observations: [{
    criterion_id: assigned[0].criterion_id,
    finding: policy,
    citations: [{ path: "policy.md", quote: "signed manifest" }],
  }] });
}

const responder = createServer(async (req, res) => {
  try {
    if (req.url === "/v1" && req.method === "GET") {
      state.fetches++;
      assert.equal(state.phase, "approve");
      res.writeHead(200, { "Content-Type": "text/plain" }).end("One approved request");
      return;
    }
    assert.equal(req.url, "/v1/chat/completions");
    assert.equal(req.method, "POST");
    let raw = "";
    req.setEncoding("utf8");
    for await (const chunk of req) {
      raw += chunk;
      assert.ok(raw.length < 2 ** 20);
    }
    state.completions++;
    const response = reply(JSON.parse(raw), serviceUrl());
    const message = typeof response === "string" ? { role: "assistant", content: response } : response;
    res.writeHead(200, { "Content-Type": "application/json" }).end(JSON.stringify({
      id: "offline",
      choices: [{ index: 0, message, finish_reason: message.tool_calls ? "tool_calls" : "stop" }],
      usage: { prompt_tokens: 20, completion_tokens: 5, total_tokens: 25 },
    }));
  } catch (error) {
    state.errors.push(error);
    res.writeHead(400).end("{}");
  }
});

function serviceUrl() {
  return "http://127.0.0.1:" + responder.address().port + "/v1";
}

function api(endpoint) {
  async function call(path, body, etag, method = body ? "POST" : "GET") {
    const url = new URL("/api/v1" + path, endpoint);
    assert.equal(url.origin, endpoint.origin);
    const headers = body ? { "Idempotency-Key": randomUUID(), "Content-Type": "application/json" } : {};
    if (etag) headers["If-Match"] = etag;
    const result = await fetch(url, {
      method, headers, body: body && JSON.stringify(body),
      redirect: "error", signal: AbortSignal.timeout(5_000),
    });
    if (!result.ok) {
      const info = (await result.json()).error;
      throw new Error(method + " " + path + " failed: " + result.status + " (" + info.code + "): " + info.message);
    }
    return result;
  }
  const json = async (...args) => (await call(...args)).json();
  async function wait(path, complete) {
    const deadline = performance.now() + 8_000;
    while (true) {
      const value = await json(path);
      if (state.errors.length) throw state.errors[0];
      if (complete(value)) return value;
      if (["failed", "cancelled", "recovery_required", "paused"].includes(value.status)
          || value.planning?.status === "blocked" || performance.now() >= deadline) {
        throw new Error(path + " did not complete (" + (value.status ?? value.planning?.status) + ")");
      }
      await delay(25);
    }
  }
  const until = (path, status = "succeeded") => wait(path, (row) => row.status === status);
  return { call, json, wait, until };
}

function text(body) {
  return { content_blocks: [{ type: "text", text: body }] };
}

async function begin(client, body, mode = "standard") {
  const session = await client.json("/sessions", {
    input: text(body), workspace_id: null, model_ref: model, harness_mode: mode,
    permission_level: "workspace_readonly", execution_mode: "trusted_local",
  });
  await client.until("/jobs/" + session.title_job_id);
  return "/runs/" + session.run.run_id;
}

async function decide(client, decision) {
  state.phase = decision;
  const before = state.fetches;
  const path = await begin(client, "Check the local release page.");
  const run = await client.until(path, "waiting_approval");
  assert.equal(state.fetches, before);
  assert.equal(run.pending_approval_ids.length, 1);
  const action = "/approvals/" + run.pending_approval_ids[0];
  const approval = await client.json(action);
  assert.deepEqual(approval.allowed_grant_scopes, ["none"]);
  assert.match(JSON.stringify(approval), /127\.0\.0\.1/);
  await client.json(action + "/decisions", {
    decision, grant_scope: "none",
    expected_version: approval.version, action_digest: approval.action_digest,
  }, JSON.stringify(String(approval.version)));
  await client.until(path);
  assert.equal(state.fetches - before, decision === "approve" ? 1 : 0);
}

async function dispatch(client) {
  state.phase = "dispatch";
  const root = "/hyperagent";
  const initial = await client.call(root);
  const config = await initial.json();
  assert.equal(config.dispatch_enabled, false);
  const { database_epoch } = await client.json(root, {
    database_epoch: config.database_epoch, enabled: true, dispatch_enabled: true, coordinator_model_ref: model,
  }, initial.headers.get("etag"), "PATCH");
  const receipt = await client.json(root + "/objectives", {
    database_epoch, text: request,
    execution_settings: {
      model_ref: model, harness_mode: "sim", permission_level: "workspace_readonly", verification_strategy: "goal",
    },
  });
  const path = root + "/objectives/" + receipt.objective_id;
  const result = await client.wait(path, (goal) => goal.closure === "completed");
  const { items } = await client.json(path + "/requirements");
  assert.equal(items.length, 1);
  assert.equal(items[0].state, "local_verified");
  const tasks = await client.json(root + "/tasks?objective_id=" + result.id);
  assert.equal(tasks.items.length, 1);
  const task = await client.json(root + "/tasks/" + tasks.items[0].id);
  assert.equal(task.execution.harness_mode, "standard");
  assert.equal(items[0].evidence.run_id, task.run_id);
  const url = path + "/deliveries/" + result.completion.id + "/outcomes";
  const outcomes = await client.json(url);
  assert.equal(outcomes.items.length, 1);
  const [item] = outcomes.items;
  assert.equal(item.requirement, request);
  assert.match(item.verification_summary, /policy\.md:1/);
  assert.equal(item.reply.session_id, task.session_id);
  assert.equal(readFileSync(join(workspace, "policy.md"), "utf8"), policy + "\n");
  const job = await client.json("/sessions/" + task.session_id + "/exports", { format: "markdown" });
  const capture = await client.until("/jobs/" + job.job_id);
  const document = await client.call("/artifacts/" + capture.result.artifact_id + "/content");
  assert.match(await document.text(), /manifest must be signed/);
  return url;
}

async function start(endpoint) {
  const client = api(endpoint);
  assert.deepEqual(cli(endpoint, "sessions").items, []);
  assert.deepEqual(cli(endpoint, "workspaces").items, []);
  const project = await client.json("/workspaces", { root_path: workspace });
  await client.json("/providers", {
    enabled: true, write_scope: { scope: "user" },
    definition: {
      name: "controlled", base_url: serviceUrl(), protocol: "openai_chat",
      model_profiles: [{
        name: "fixture", context_window_tokens: 1_050_000, max_output_tokens: 128_000,
        vision: false, tool_calling: true, structured_output: false,
      }],
    },
  });
  const chat = await begin(client, "Hello.", "sim");
  const final = await client.until(chat);
  assert.equal(final.usage.total_tokens, 25);
  await decide(client, "reject");
  await decide(client, "approve");
  const delivery = await dispatch(client);
  state.phase = "ask";
  const pending = await begin(client, "Ask me for the region.");
  const { generation } = await client.until(pending, "waiting_input");
  const questions = await client.json(pending + "/questions");
  assert.equal(questions.items.length, 1);
  return { project: project.id, pending, generation, question: questions.items[0].id, delivery };
}

async function resume(endpoint, saved) {
  const client = api(endpoint);
  const workspaces = cli(endpoint, "workspaces").items;
  const sessions = cli(endpoint, "sessions").items;
  assert.deepEqual(workspaces.map((item) => item.id), [saved.project]);
  assert.equal(sessions.length, 5);
  const verified = await client.json(saved.delivery);
  assert.match(verified.items[0].verification_summary, /policy\.md:1/);
  const wait = await client.until(saved.pending, "waiting_input");
  assert.equal(wait.generation, saved.generation);
  await client.json(saved.pending + "/inputs", {
    kind: "answer", question_id: saved.question, expected_generation: wait.generation, input: text("Central"),
  }, JSON.stringify(String(wait.version)));
  await client.until(saved.pending);
  const calls = await client.json(saved.pending + "/invocations");
  assert.equal(calls.items.length, 1);
  assert.equal(state.fetches, 1);
  const counts = Object.fromEntries(["chat", "reject", "approve", "dispatch", "ask"]
    .map((phase) => [phase, state.requests.filter((name) => name === phase).length]));
  assert.deepEqual(counts, { chat: 1, reject: 3, approve: 3, dispatch: 5, ask: 2 });
  return { workspaces: workspaces.length, sessions: sessions.length, requests: counts };
}

try {
  for (const folder of [profile, workspace, env.LOCALAPPDATA, env.APPDATA]) mkdirSync(folder);
  for (const exe of ["python.exe", "python3.exe", "py.exe", "node.exe"]) {
    const check = spawnSync(join(system, "where.exe"), [exe], { ...options, timeout: 5_000 });
    assert.equal(check.status, 1, exe + " must not be on the service search path");
  }
  writeFileSync(join(workspace, "policy.md"), policy + "\n", { flag: "wx" });
  await new Promise((done, fail) => responder.once("error", fail).listen(0, "127.0.0.1", done));
  let saved;
  await withService(async (endpoint) => { saved = await start(endpoint); });
  let result;
  await withService(async (endpoint) => { result = await resume(endpoint, saved); });
  assert.deepEqual(state.errors, []);
  console.log(JSON.stringify({
    build: receipt.sourceHash, serviceStarts: state.starts, localCompletions: state.completions, ...result,
    checks: ["cli", "chat", "denial", "approval", "dispatch", "independent-review", "markdown", "recovery"],
  }));
} finally {
  responder.close();
  responder.closeAllConnections();
  const target = realpathSync.native(temp);
  assert.equal(dirname(target), home);
  assert.ok(basename(target).startsWith("zeekagent-portable-") && !lstatSync(temp).isSymbolicLink());
  rmSync(target, { recursive: true, force: true, maxRetries: 3 });
}
