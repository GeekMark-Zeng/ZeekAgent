import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { answer, observations, scope, tool } from "../coordination/scenario.mjs";
import { begin, chat, configure, model, project, result, workspace } from "../providers/service.mjs";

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
