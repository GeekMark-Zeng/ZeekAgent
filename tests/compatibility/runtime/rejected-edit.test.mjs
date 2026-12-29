import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { answer, observations, scope, tool } from "../coordination/scenario.mjs";
import { begin, chat, configure, messages, model, project, result, workspace } from "../providers/service.mjs";

test("an incomplete revision reports an argument rejection without dispatching the edit", async (t) => {
  const { folder, restart } = await project(t);
  const file = "note.txt";
  await writeFile(join(folder, file), "original");
  const fixture = await chat(t, (data) => {
    const selection = scope(data);
    if (selection) return selection;
    if (!observations(data).length) {
      return tool("edit", {
        path: file,
        expected_digest: "sha256:" + "a".repeat(62),
        edits: [{ old_text: "original", new_text: "replacement" }],
      });
    }
    return answer("The revision did not match the expected format. No change was made.");
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Edit the note in note.txt.", {
      workspace_id: await workspace(client, folder),
      permission_level: "workspace_full",
    });
    const run = await result(client, task);
    fixture.check();
    assert.equal(run.status, "succeeded", run.reason);
    const results = (await messages(client, task)).flatMap(m => m.content_blocks)
      .filter(b => b.type === "tool_result" && b.tool_name === "edit");
    assert.equal(results.length, 1);
    assert.equal(results[0].data.native_invalid_tool_call, true);
    assert.equal(results[0].data.operation_id, null);
    assert.match(results[0].text, /expected_digest/);
    assert.equal(await readFile(join(folder, file), "utf8"), "original");
  });
});

test("three equivalent workspace errors pause despite distinct operation receipts", async (t) => {
  const { folder, restart } = await project(t);
  const fixture = await chat(t, (data) => {
    const selection = scope(data);
    if (selection) return selection;
    return observations(data).length < 3
      ? tool("run", { program: "node", argv: ["-e", "process.exit(3)"], input_paths: [] })
      : answer("The command failed.");
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Check the local executable.", { workspace_id: await workspace(client, folder) });
    const run = await result(client, task);
    fixture.check();
    const results = (await messages(client, task)).flatMap((m) => m.content_blocks)
      .filter((b) => b.type === "tool_result" && b.tool_name === "run");
    assert.equal(new Set(results.map((r) => r.data.operation_id)).size, 3);
    assert.ok(results.every((r) => r.data.failed && JSON.parse(r.text).exit_code === 3));
    assert.equal(run.status, "paused");
  });
});

test("different failures of an unchanged command do not count as no progress", async (t) => {
  const { folder, restart } = await project(t);
  const fixture = await chat(t, (data) => {
    const selection = scope(data);
    if (selection) return selection;
    return observations(data).length < 3
      ? tool("run", { program: "node", argv: ["-e", "console.error(process.pid);process.exit(3)"], input_paths: [] })
      : answer("The results differed.");
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Compare command outputs.", { workspace_id: await workspace(client, folder) });
    const run = await result(client, task);
    fixture.check();
    assert.equal(run.status, "succeeded");
  });
});
