// Exercise public HTTP operations on a private native store. Responses come from
// the deterministic loopback model. No credentials or user profile are loaded.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFileSync } from "node:fs";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import Ajv2020 from "ajv/dist/2020.js";
import {
  coordinator as hyper,
  modelName,
  registerProvider,
  repo,
  withService,
} from "../../benchmarks/native-service.mjs";
import { exactlyOne, keepScope, withLoopback } from "../../benchmarks/release-model.mjs";

export { hyper, modelName, registerProvider };
export const objectives = hyper + "/objectives";
export const conversations = hyper + "/conversations";
export const tasks = hyper + "/tasks";
export const note = "Signed \u0394 release, 03\n";
export const outcomes = (path, id) => path + "/deliveries/" + id + "/outcomes";
export const row = (page) => exactlyOne(page.items, "item in page");
const final = new Set([
  "succeeded",
  "failed",
  "cancelled",
  "recovery_required",
  "waiting_input",
  "waiting_approval",
  "paused",
]);
const validator = new Ajv2020({ strict: false, validateFormats: false });
const { components } = JSON.parse(readFileSync(join(repo, "contracts/api/openapi/openapi.json")));
validator.addSchema({ components }, "urn:zeek:response");

export function schema(name, value) {
  const validate = validator.getSchema("urn:zeek:response#/components/schemas/" + name);
  assert.ok(validate, "Unknown schema " + name);
  assert.ok(validate(value), name + ": " + validator.errorsText(validate.errors));
  return value;
}

function response(content, name, body) {
  const message = { role: "assistant", content };
  if (name) {
    message.tool_calls = [
      {
        type: "function",
        id: randomUUID(),
        function: { name, arguments: JSON.stringify(body) },
      },
    ];
  }
  return {
    id: "local",
    choices: [{ index: 0, message, finish_reason: name ? "tool_calls" : "stop" }],
    usage: { prompt_tokens: 20, completion_tokens: 5, total_tokens: 25 },
  };
}
export const answer = (value) => response(typeof value === "string" ? value : JSON.stringify(value));
export const tool = (name, args) => response(null, name, args);
export const names = (data) => new Set(data.tools?.map((item) => item.function.name));
export const scope = (data) => names(data).has("resolve_task_scope") && tool("resolve_task_scope", keepScope);
export const system = (data) => JSON.stringify(data.messages[0].content);
export const planning = (data) => system(data).includes("Propose the outcomes");
export const reviewing = (data) => system(data).includes("independent read-only verifier");
export const body = (message) =>
  JSON.parse(Array.isArray(message.content) ? message.content[0].text : message.content);
export const observations = (data) => data.messages.filter((m) => m.role === "tool").map(body);
export const decisions = (data) => body(data.messages[1]).assigned;
export const plan = (text, workspace, outcome = "Inspect the signed manifest requirement") => ({
  summary: "Review local agreement",
  proposals: [{ outcome, workspace_reference: workspace }],
  dependencies: [],
  source_assignments: [{ quote: text, owner_index: 0, participant_indices: [0] }],
});

export function assurance(lines, path, changed = false) {
  const references = { dependency_paths: [path], process_ids: [], status: "passed" };
  return tool("submit_verification", {
    ...references,
    summary: "I inspected the recorded release and its signature.",
    findings: [],
    affected_paths: changed ? [path] : [],
    acceptance_items: lines.map((requirement) => ({
      ...references,
      requirement,
      evidence_kind: "inspection",
      evidence: "Observed signed release 03 in the local release document.",
    })),
  });
}

export function barrier() {
  const started = Promise.withResolvers(),
    release = Promise.withResolvers();
  const bounded = async (promise, ms) => {
    const controller = new AbortController();
    try {
      return await Promise.race([
        promise,
        sleep(ms, null, { signal: controller.signal }).then(() => assert.fail("Wait exceeded " + ms + " ms")),
      ]);
    } finally {
      controller.abort();
    }
  };
  return {
    start: () => bounded(started.promise, 8000),
    release: () => release.resolve(),
    async pause() {
      started.resolve();
      await bounded(release.promise, 8000);
    },
  };
}

export async function scenario(handler, run) {
  const tmp = join(repo, ".dev/studio-client/tmp");
  await mkdir(tmp, { recursive: true });
  const parent = await realpath(tmp);
  const root = await mkdtemp(join(parent, "coordination-"));
  const profile = join(root, "profile");
  const folder = join(root, "Release");
  const calls = [];
  const model = {
    count: 0,
    async respond(data) {
      calls.push(data);
      assert.equal(data.max_completion_tokens, 128_000);
      if (system(data).includes("conversation title")) return answer("Conversation overview");
      assert.ok(handler, "Unexpected model call");
      return handler(data, calls.length, folder, root);
    },
  };
  const restart = (action) => withService(profile, action);
  try {
    await mkdir(folder);
    await withLoopback(model, async (endpoint, check) => {
      const context = { profile, root, folder, calls, endpoint, restart, check };
      await run(context);
      check();
    });
  } finally {
    assert.equal(dirname(root), parent);
    assert.equal(await realpath(root), root);
    await rm(root, { recursive: true, maxRetries: 5, retryDelay: 200 });
  }
}

export async function local(handler, run) {
  return scenario(handler, (ctx) => ctx.restart((client) => run(client, ctx)));
}

export async function configure(client, fields = { enabled: true }) {
  const state = await client.patch(hyper, fields, { hyper: true });
  return schema("HyperState", state).database_epoch;
}

export async function install(client, endpoint, dispatch = false) {
  await registerProvider(client, endpoint);
  return configure(client, { enabled: true, dispatch_enabled: dispatch, coordinator_model_ref: modelName });
}

export function register(client, folder, name) {
  return client.post("/workspaces", { root_path: folder, ...(name ? { name } : {}) }, randomUUID(), 201);
}

export async function objective(client, epoch, text, extra = {}, key = randomUUID()) {
  const response = await client.post(objectives, { database_epoch: epoch, text, ...extra }, key);
  schema("HyperInputReceipt", response);
  return objectives + "/" + response.objective_id;
}

export async function wait(client, path, done, ms = 8000) {
  const signal = AbortSignal.timeout(ms);
  while (true) {
    const item = await client.get(path, { signal });
    if (await done(item)) return item;
    await sleep(25, null, { signal });
  }
}

export async function planned(client, path) {
  return schema(
    "HyperObjectiveDetail",
    await wait(client, path, (g) => ["proposed", "blocked"].includes(g.planning?.status)),
  );
}
export async function finished(client, id, ms) {
  return schema("Run", await wait(client, "/runs/" + id, (r) => final.has(r.status), ms));
}
export async function detail(client, goal) {
  const page = await wait(client, tasks + "?objective_id=" + goal, (p) => p.items.length === 1);
  const path = tasks + "/" + row(schema("HyperTaskPage", page)).id;
  return schema("HyperTaskDetail", await client.get(path));
}
export async function update(
  client,
  path,
  epoch,
  version,
  data,
  { method = "POST", id = randomUUID(), status = 202 } = {},
) {
  return client.get(path, {
    method,
    body: { database_epoch: epoch, ...data },
    id,
    status,
    etag: '"' + version + '"',
  });
}

export async function say(client, epoch, text, { chat, goal, settings, extra } = {}) {
  const target = goal ? "/" + goal + "/inputs" : chat ? "?conversation_id=" + chat : "?new_conversation=true";
  const started = await client.post(objectives + target, {
    database_epoch: epoch,
    text,
    interpretation: "conversation",
    ...(settings ? { new_task_settings: settings } : {}),
    ...extra,
  });
  const path = conversations + "/" + started.conversation_id + "/turns";
  const turn = (page) => page.items.find((r) => r.id === started.turn_id);
  const page = await wait(client, path, (value) => turn(value) && turn(value).status !== "pending");
  return turn(schema("HyperConversationTurnPage", page));
}

export const policyFact = "A signed manifest is required.";
export const policyPrompt = (folder) =>
  'Read policy.md in "' + folder + '" and identify the required manifest, read-only.';
export function inspectPolicy(data, folder, valid = true) {
  const text = policyPrompt(folder);
  if (planning(data)) return answer(plan(text, folder));
  const last = data.messages.at(-1);
  if (last.role !== "tool") return tool(names(data).has("read_file") ? "read_file" : "read", { path: "policy.md" });
  if (!reviewing(data)) return answer("The manifest must be signed.");
  const [assigned] = decisions(data);
  assert.equal(assigned.requirement, text);
  return tool("submit_verification", {
    observations: [
      {
        criterion_id: assigned.criterion_id,
        finding: policyFact,
        citations: [{ path: "policy.md", quote: valid ? "signed manifest" : "unsigned manifest" }],
      },
    ],
  });
}

export async function launch(client, { endpoint, folder }, settings = {}) {
  await writeFile(join(folder, "policy.md"), policyFact + "\n");
  const epoch = await install(client, endpoint, true);
  await register(client, folder);
  const path = await objective(client, epoch, policyPrompt(folder), {
    execution_settings: { model_ref: modelName, harness_mode: "sim", verification_strategy: "goal", ...settings },
  });
  const goal = await planned(client, path);
  assert.equal(goal.planning.status, "proposed");
  const page = await wait(client, tasks + "?objective_id=" + goal.id, (p) => p.items[0]?.state === "dispatched");
  const taskPath = tasks + "/" + row(page).id;
  const task = schema("HyperTaskDetail", await client.get(taskPath));
  assert.ok(task.run_id);
  return { epoch, path, taskPath, task };
}

export async function updates(client, goal, purpose, expanded = true) {
  const url = hyper + "/notifications?objective_id=" + goal + (expanded ? "&include_execution_summaries=true" : "");
  return schema("HyperNotificationPage", await client.get(url)).items.filter((row) => row.purpose === purpose);
}
