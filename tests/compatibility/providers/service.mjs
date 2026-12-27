import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm } from "node:fs/promises";
import { dirname, join } from "node:path";
import { repo, withService } from "../../benchmarks/native-service.mjs";
import { answer, schema, wait } from "../coordination/scenario.mjs";
import { localModel } from "./fixture.mjs";

export { answer, schema, wait };
export const final = (item) =>
  ["succeeded", "failed", "cancelled", "recovery_required", "waiting_input", "waiting_approval", "paused"].includes(
    item.status,
  );

export async function project(t) {
  const base = join(repo, ".dev/studio-client/tmp");
  await mkdir(base, { recursive: true });
  const parent = await realpath(base);
  const root = await mkdtemp(join(parent, "provider-contract-"));
  t.after(async () => {
    assert.equal(dirname(root), parent);
    assert.equal(await realpath(root), root);
    await rm(root, { recursive: true, maxRetries: 5, retryDelay: 200 });
  });
  const profile = join(root, "profile");
  const folder = join(root, "project");
  await mkdir(folder);
  return { root, folder, profile, restart: (run) => withService(profile, run) };
}

export function model(name = "fixture", overrides = {}) {
  return {
    name,
    context_window_tokens: 1_050_000,
    max_output_tokens: 128_000,
    vision: false,
    tool_calling: false,
    structured_output: false,
    ...overrides,
  };
}

export async function configure(client, endpoint, definition = {}, options = {}) {
  assert.match(endpoint, /^http:\/\/127\.0\.0\.1:\d+\/v1$/);
  const body = {
    enabled: true,
    write_scope: { scope: "user" },
    ...options,
    definition: {
      name: "controlled",
      protocol: "openai_chat",
      base_url: endpoint,
      model_profiles: [model()],
      ...definition,
    },
  };
  return schema("Provider", await client.post("/providers", body, randomUUID(), 201));
}

export function begin(client, text, options = {}, key = randomUUID(), status = 201) {
  return client.post(
    "/sessions",
    {
      input: { content_blocks: [{ type: "text", text }] },
      model_ref: "controlled/fixture",
      workspace_id: null,
      harness_mode: "sim",
      permission_level: "workspace_readonly",
      execution_mode: "trusted_local",
      ...options,
    },
    key,
    status,
  );
}

export const runPath = (task) => "/runs/" + task.run.run_id;
export const sessionPath = (task) => "/sessions/" + task.session.id;
export async function result(client, task) {
  return schema("Run", await wait(client, runPath(task), final));
}
export async function messages(client, task) {
  return schema("MessagePage", await client.get(sessionPath(task) + "/messages")).items;
}
export async function settled(client, job) {
  const id = typeof job === "string" ? job : job.job_id;
  return schema("Job", await wait(client, "/jobs/" + id, final));
}

export async function workspace(client, folder) {
  return (await client.post("/workspaces", { root_path: folder }, randomUUID(), 201)).id;
}

export function chat(t, handle) {
  const exchanges = [];
  return localModel(t, ({ method, path, body }) => {
    assert.equal(method, "POST");
    assert.equal(path, "/v1/chat/completions");
    assert.equal(body.max_completion_tokens, 128_000);
    if (JSON.stringify(body.messages[0].content).includes("conversation title")) {
      return answer("Conversation overview");
    }
    return handle(body, exchanges.push(body));
  }).then((fixture) => ({ ...fixture, exchanges }));
}
