import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { answer, observations, scope, tool } from "../coordination/scenario.mjs";
import { begin, chat, configure, messages, model, project, result, workspace } from "../providers/service.mjs";

test("a validation probe sees runtime capabilities and no workspace files", async (t) => {
  const { folder, restart } = await project(t);
  await writeFile(join(folder, "not-an-input.txt"), "private project data");
  let observed;
  const fixture = await chat(t, (request) => {
    const constraint = scope(request);
    if (constraint) return constraint;
    const results = observations(request);
    if (!results.length) return tool("run", {
      program: "node",
      argv: ["-p", "JSON.stringify([require('node:fs').readdirSync('.'), typeof require('node:sqlite').DatabaseSync])"],
      input_paths: [],
    });
    observed = results.at(-1);
    return answer("Checked the runtime.");
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Check the runtime without using the project.", {
      workspace_id: await workspace(client, folder),
    });
    await result(client, task);
  });
  fixture.check();
  assert.equal(observed?.exit_code, 0, JSON.stringify(observed));
  assert.deepEqual(JSON.parse(observed.stdout), [[], "function"]);
});

test("a short preview preserves both ends of the log and the actor can recover the omitted text", async (t) => {
  const { folder, restart } = await project(t);
  let observed, loaded, full;
  const fixture = await chat(t, (request) => {
    const constraint = scope(request);
    if (constraint) return constraint;
    const results = observations(request);
    if (!results.length) return tool("run", {
      program: "node",
      argv: ["-e", "console.log('BEGIN'+'x'.repeat(8500)+'CENTER'+'y'.repeat(10000)+'END')"],
      input_paths: [],
    });
    observed = results[0];
    if (results.length === 1) return tool("search_tools", { query: "read_artifact", load: true });
    if (results.length === 2) {
      loaded = results[1];
      return tool("read", { artifact_id: observed.stdout_artifact_id, offset: 8500, max_bytes: 24 });
    }
    full = results[2];
    return answer("Inspected the middle of the output.");
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Inspect a long validation log.", { workspace_id: await workspace(client, folder) });
    assert.equal((await result(client, task)).status, "succeeded");
    const raw = (await messages(client, task)).flatMap((m) => m.content_blocks)
      .find((b) => b.type === "tool_result" && b.tool_name === "run");
    assert.match(raw.text, /CENTER/);
    assert.ok(JSON.parse(raw.text).stdout_digest);
  });
  fixture.check();
  assert.equal(observed?.exit_code, 0);
  assert.equal(observed.stdout_preview_truncated, true);
  assert.ok(observed.stdout.length <= 2000);
  assert.match(observed.stdout, /^BEGIN/);
  assert.match(observed.stdout, /END\s*$/);
  assert.doesNotMatch(observed.stdout, /CENTER/);
  assert.equal(observed.launch_refs, undefined);
  assert.equal(loaded.loaded_next_turn, "read_artifact");
  assert.match(full.content, /CENTER/);
});
