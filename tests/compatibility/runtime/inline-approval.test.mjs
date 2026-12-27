import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import test from "node:test";
import { names, scope, tool } from "../coordination/scenario.mjs";
import {
  answer,
  begin,
  chat,
  configure,
  final,
  model,
  project,
  result,
  runPath,
  wait,
  workspace,
} from "../providers/service.mjs";

const topic = { type: "object", properties: { topic: { type: "string" } }, required: ["topic"] };
const decision = {
  type: "object",
  required: ["approved"],
  properties: { approved: { type: "boolean" } },
};
const document = {
  schema_version: "zeek.workflow/1",
  id: "approval",
  version: "1",
  state_schema: { type: "object", additionalProperties: false },
  input_schema: topic,
  output_schema: decision,
  entry: "approve",
  nodes: {
    approve: {
      type: "approval",
      prompt: "Confirm the release note?",
      decision_field: "approved",
      input_schema: topic,
      bindings: { topic: { from: "/input/topic" } },
      output_schema: decision,
    },
  },
  edges: [{ from: "approve", to: "END" }],
  output_bindings: { approved: { from: "/nodes/approve/output/approved" } },
};

test("a single developer resumes a sealed approval across restart without another model actor", async (t) => {
  const { folder, restart } = await project(t);
  let workflow;
  const steps = [];
  const peer = await chat(t, (input) => {
    const pick = scope(input);
    if (pick) return pick;
    steps.push(input);
    if (steps.length === 1) return tool("search_tools", { query: "run_workflow", load: true });
    if (steps.length === 2) {
      assert.ok(names(input).has("run_workflow"));
      return tool("run_workflow", { workflow_id: workflow.id, input: { topic: "release note" } });
    }
    return answer("Decision recorded.");
  });
  const path = await restart(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    workflow = await client.post(
      "/workflows",
      { name: "Release decision", enabled: true, write_scope: { scope: "user" }, document },
      randomUUID(),
      201,
    );
    const task = await begin(client, "Use the Release decision workflow to confirm my note.", {
      workspace_id: await workspace(client, folder),
      permission_level: "workspace_full",
      harness_mode: "sim",
    });
    const paused = await result(client, task);
    peer.check();
    assert.equal(paused.status, "waiting_input", paused.reason);
    assert.equal(steps.length, 2);
    return runPath(task);
  });
  await restart(async (client) => {
    const run = await client.get(path);
    const questions = (await client.get(path + "/questions")).items;
    assert.equal(questions.length, 1);
    assert.equal(questions[0].status, "pending");
    await client.post(
      path + "/inputs",
      {
        kind: "answer",
        question_id: questions[0].id,
        expected_generation: run.generation,
        input: { content_blocks: [{ type: "text", text: JSON.stringify({ approved: true }) }] },
      },
      randomUUID(),
      202,
      { etag: '"' + run.version + '"' },
    );
    const done = await wait(client, path, (r) => r.status !== "waiting_input" && final(r));
    peer.check();
    assert.equal(done.status, "succeeded", done.reason);
    assert.equal(steps.length, 3);
    const actors = (await client.get(path + "/invocations")).items;
    assert.deepEqual(actors.map((a) => a.kind).sort(), ["main_agent", "workflow"]);
    assert.equal(actors.find((a) => a.kind === "workflow").parent_id, actors.find((a) => a.kind === "main_agent").id);
    const exchanges = steps.at(-1).messages.filter((message) => message.role === "tool");
    assert.equal(exchanges.length, 2, JSON.stringify(exchanges));
    assert.match(JSON.stringify(exchanges.at(-1)), /succeeded/);
  });
});
