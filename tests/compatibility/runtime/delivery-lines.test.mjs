// Read the same immutable delivery through each Studio view and the recorded changes API.
import assert from "node:assert/strict";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { answer, row, schema, scope, tool } from "../coordination/scenario.mjs";
import {
  begin,
  chat,
  configure,
  model,
  project,
  result,
  runPath,
  sessionPath,
  workspace,
} from "../providers/service.mjs";

const file = "note.txt";
const content = "First line.\nSecond line.\nThird line.\n";
const counts = (entry) => [entry.added_lines, entry.deleted_lines];

async function views(client, task, run) {
  const path = runPath(task);
  const sessions = schema("RunPage", await client.get(sessionPath(task) + "/runs"));
  const turns = schema("RunPage", await client.get("/turns/" + run.turn_id + "/runs"));
  const snapshot = schema("RunSnapshot", await client.get(path + "/snapshot"));
  const projections = {
    getRun: run,
    listSessionRuns: row(sessions),
    listTurnRuns: row(turns),
    getRunSnapshot: snapshot.run,
  };
  const observed = {};
  const files = schema("RunChanges", await client.get(path + "/changes"));
  assert.equal(files.total, 1);
  const change = row({ items: files.files });
  assert.equal(change.path, file);
  assert.deepEqual(counts(change), [3, 0]);
  const first = run.phases.find((p) => p.phase === "response").details.delivery;
  assert.ok(first.final_message_id);
  const preview = schema(
    "FileChangePreview",
    await client.get(
      path + "/change-diff?path=" + file + "&delivery_message_id=" + encodeURIComponent(first.final_message_id),
    ),
  );
  assert.equal(preview.path, file);
  assert.deepEqual(counts(preview), counts(change));
  assert.match(preview.diff, /\+First line\.\n\+Second line\.\n\+Third line\./);
  assert.doesNotMatch(preview.diff, /manual edit/);
  for (const [name, item] of Object.entries(projections)) {
    assert.equal(item.id, run.id);
    const delivery = item.phases.find((p) => p.phase === "response").details.delivery;
    assert.equal(delivery.final_message_id, first.final_message_id);
    const written = row({ items: delivery.files });
    assert.equal(written.path, file);
    assert.equal(written.after_hash, change.after_hash);
    observed[name] = counts(written);
  }
  return { observed, expected: Object.fromEntries(Object.keys(projections).map((name) => [name, counts(change)])) };
}

test("all delivery views keep recorded line counts after a later edit at the same path", async (t) => {
  const { root, folder, restart } = await project(t);
  const ceiling = process.env.GIT_CEILING_DIRECTORIES;
  process.env.GIT_CEILING_DIRECTORIES = root;
  t.after(() => {
    if (ceiling === undefined) delete process.env.GIT_CEILING_DIRECTORIES;
    else process.env.GIT_CEILING_DIRECTORIES = ceiling;
  });
  const responses = [tool("write", { path: file, content }), answer("Wrote three lines to note.txt.")];
  const peer = await chat(t, (input) => {
    const selection = scope(input);
    if (selection) return selection;
    assert.ok(responses.length, "No extra inference is needed to read delivery statistics.");
    return responses.shift();
  });
  const { task, before } = await restart(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Create a three-line note in note.txt.", {
      workspace_id: await workspace(client, folder),
      permission_level: "workspace_full",
    });
    const run = await result(client, task);
    peer.check();
    assert.equal(run.status, "succeeded", run.reason);
    assert.equal(await readFile(join(folder, file), "utf8"), content);
    return { task, before: await views(client, task, run) };
  });
  await writeFile(join(folder, file), "manual edit\n");
  const after = await restart(async (client) => views(client, task, await result(client, task)));
  peer.check();
  assert.deepEqual(
    { before: before.observed, after: after.observed },
    { before: before.expected, after: after.expected },
  );
});
