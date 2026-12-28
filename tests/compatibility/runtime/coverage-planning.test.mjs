import assert from "node:assert/strict";
import test from "node:test";
import { scope } from "../coordination/scenario.mjs";
import { reply } from "../providers/fixture.mjs";
import { begin, chat, configure, model, project, result, workspace } from "../providers/service.mjs";

const work = "Implement a database import CLI. Run tests that verify invalid quantities and persisted totals.";

async function opening(t, mode, strategy, prompt = work) {
  const { folder, restart } = await project(t);
  let request;
  const fixture = await chat(t, (data) => {
    const pick = scope(data);
    if (pick) return pick;
    request = data;
    return reply(400, { error: { code: "invalid_value", message: "End this planning fixture." } });
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const start = await begin(client, prompt, {
      harness_mode: mode,
      verification_strategy: strategy,
      permission_level: "workspace_full",
      workspace_id: await workspace(client, folder),
    });
    await result(client, start);
  });
  fixture.check();
  assert.ok(request);
  return JSON.stringify(request.messages.filter((message) => message.role === "system"));
}

for (const strategy of ["standard", "goal"]) {
  test(strategy + " can plan distinct checks from the effective review policy before writing files", async (t) => {
    const current = await opening(t, "standard", strategy);
    assert.match(current, /input_types/);
    assert.match(current, /failure_recovery/);
    assert.match(current, /if_applicable/);
    assert.equal(current.includes("independent_composition"), strategy === "goal");
    assert.equal(current.includes("independently derived expected values"), strategy === "goal");
  });
}

test("a self-directed task receives no formal test obligations", async (t) => {
  assert.doesNotMatch(await opening(t, "sim", "standard"), /input_types|independent_composition/);
});

test("a Node database assignment exposes the actual test runner before the first write", async (t) => {
  const current = await opening(t, "standard", "goal", "Use Node.js for the CLI. " + work);
  assert.match(current, /node:test/);
  assert.match(current, /node --test/);
});

test("a Goal measurement identifies the need for a named assertion before timing starts", async (t) => {
  const task = "Use Node.js. Command: node sync.mjs <db>. " + work + " Measure throughput with a fixed seed.";
  const current = await opening(t, "standard", "goal", task);
  assert.match(current, /node_measurement/);
  assert.match(current, /node_cli_boundaries/);
});

test("a plain Node task does not acquire benchmark instructions", async (t) => {
  const current = await opening(t, "standard", "goal", "Use Node.js. " + work + " No benchmark is needed.");
  assert.doesNotMatch(current, /node_measurement/);
});

test("a language-neutral assignment is not directed to a specific runner", async (t) => {
  assert.doesNotMatch(await opening(t, "standard", "goal"), /node_tests/);
});

test("mentioning a database in a chat does not start test planning", async (t) => {
  const chat = "What is a relational database? Explain in one sentence.";
  assert.doesNotMatch(await opening(t, "standard", "standard", chat), /input_types|failure_recovery/);
});

test("rendered checks expose the real control and viewport requirements before development", async (t) => {
  const plan = await opening(
    t,
    "standard",
    "standard",
    "Build a web page with keyboard navigation on desktop and touch controls on phones.",
  );
  assert.match(plan, /browser_checks/);
  assert.match(plan, /keyboard.{1,18}desktop/);
  assert.match(plan, /touch.{1,18}narrow/);
  assert.doesNotMatch(plan, /input_types/);
});
