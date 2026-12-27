// Exercise public recovery endpoints against a new profile, isolated workspace and loopback model in each test.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { setTimeout as sleep } from "node:timers/promises";
import { answer, finished, names, schema, scope, tool, wait } from "../coordination/scenario.mjs";
import {
  begin,
  chat,
  configure,
  final,
  messages,
  model,
  project,
  result,
  runPath,
  sessionPath,
  workspace,
} from "../providers/service.mjs";

const originalNote = "Draft edition 11.\n";
const conclusion = "Complete at the original boundary.";
const permission = "workspace_readonly";
const etag = (version) => ({ etag: '"' + version + '"' });
const expected = (run, point) => ({ expected_generation: run.generation, checkpoint_ref: point.checkpoint_ref });
const preview = (client, src, key, code = 201) =>
  client.post(runPath(src.task) + "/resume-previews", expected(src.run, src.point), key, code, etag(src.run.version));

function confirm(client, { task, run, point }, review, key, code = 202) {
  return client.post(
    runPath(task) + "/resume",
    {
      action: "replay",
      ...expected(run, point),
      expected_version: run.version,
      preview_id: review.id,
      impact_digest: review.impact_digest,
    },
    key,
    code,
    etag(run.version),
  );
}

async function checkpoints(client, task) {
  return schema("CheckpointPage", await client.get(sessionPath(task) + "/checkpoints")).items;
}

test("checkpoint history distinguishes pending recovery from running work without enabling replay", async (t) => {
  const { restart, folder } = await project(t);
  const fixture = await chat(t, () => null);
  await restart(async (client) => {
    await configure(client, fixture.endpoint);
    const task = await begin(client, "Read the release note.", { workspace_id: await workspace(client, folder) });
    const run = await result(client, task);
    assert.equal(run.status, "recovery_required");
    const points = await checkpoints(client, task);
    assert.ok(points.length);
    assert.ok(points.every(p => p.recoverable === false));
    const reason = "Resolve the pending recovery in this conversation before replay.";
    assert.equal(points[0].reason, reason);
    const rejected = await preview(client, { task, run, point: points[0] }, randomUUID(), 409);
    assert.equal(rejected.error.code, "session_busy");
    assert.equal(rejected.error.message, reason);
    assert.equal(fixture.exchanges.length, 1);
  });
});

function paths(task, run, point) {
  return (
    sessionPath(task) + "/checkpoints/" + point.checkpoint_ref.checkpoint_id + "?run_id=" + run.id + "&section=paths"
  );
}

async function source(t, { pause = false, readOnly = false, later } = {}) {
  const { folder, restart: start } = await project(t);
  const previous = process.env.GIT_CEILING_DIRECTORIES;
  process.env.GIT_CEILING_DIRECTORIES = dirname(folder);
  t.after(() => {
    if (previous === undefined) delete process.env.GIT_CEILING_DIRECTORIES;
    else process.env.GIT_CEILING_DIRECTORIES = previous;
  });
  await writeFile(join(folder, "report.txt"), "Signed edition 11.\n");
  const steps = [tool("read", { path: "report.txt" })];
  if (!readOnly) steps.push(tool("write", { path: "note.txt", content: originalNote }));
  // Three matching failures exercise an actual resumable boundary without editing the store.
  if (pause) for (let i = 0; i < 3; i++) steps.push(tool("read", { path: "extension.txt" }));
  else steps.push(answer(conclusion));

  const after = [];
  const peer = await chat(t, (data) => {
    const selection = scope(data);
    if (selection) return selection;
    if (steps.length) return steps.shift();
    after.push(data);
    if (later) return later(data, after.length);
    assert.fail("Unexpected request after checkpoint");
  });
  const state = await start(async (client) => {
    await configure(client, peer.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const workspace_id = await workspace(client, folder);
    const text = readOnly
      ? "Inspect report.txt."
      : "Read report.txt, create note.txt, then check the optional extension.";
    const task = schema(
      "SessionStarted",
      await begin(client, text, {
        workspace_id,
        execution_mode: "isolated",
        permission_level: readOnly ? permission : "workspace_full",
      }),
    );
    const run = await result(client, task);
    peer.check();
    assert.equal(run.status, pause ? "paused" : "succeeded", run.reason);
    assert.equal(run.checkpoint_sync, "confirmed");
    assert.equal(steps.length, 0);
    const points = await checkpoints(client, task);
    const point = points.find((row) => row.superstep === 2);
    assert.ok(point);
    assert.equal(point.source_run_id, run.id);
    assert.equal(point.generation, run.generation);
    if (!pause) assert.equal(point.recoverable, true);
    return { task, run, point, points, workspace_id };
  });
  return { ...state, start, folder, after };
}

async function tools(client, task) {
  const page = schema("AttemptPage", await client.get(runPath(task) + "/attempts"));
  assert.equal(page.next_cursor, null);
  return page.items.filter((a) => a.kind === "tool");
}

test("a paused run rejects stale continuation and historical replay before any model call", async (t) => {
  const src = await source(t, { pause: true });
  const { run, task } = src;
  await src.start(async (client) => {
    const prior = await tools(client, task);
    const body = { action: "continue", ...expected(run, run), expected_version: run.version };
    const path = runPath(task) + "/resume";
    for (const [patch, status, reason] of [
      [{ expected_version: run.version + 1 }, 412, "version_conflict"],
      [{ expected_generation: run.generation + 1 }, 409, "run_generation_conflict"],
      [{ checkpoint_ref: src.point.checkpoint_ref }, 409, "dependency_conflict"],
      [{ resume_values: { note: "unconfirmed" } }, 409, "dependency_conflict"],
    ]) {
      const response = await client.post(
        path,
        { ...body, ...patch },
        undefined,
        status,
        etag(patch.expected_version ?? run.version),
      );
      assert.equal(response.error.code, reason);
    }
    assert.equal((await preview(client, src, undefined, 409)).error.code, "session_busy");
    assert.deepEqual(await tools(client, task), prior);
    assert.equal((await client.get(runPath(task))).status, "paused");
  });
  assert.equal(src.after.length, 0);
});

test("continuing after restart retains the effective tools once and waits for worker acknowledgement", async (t) => {
  const src = await source(t, { pause: true, later: () => answer("Kept the saved draft. The extension is missing.") });
  const { task, run, folder } = src;
  await src.start(async (client) => {
    const attempts = await tools(client, task);
    const successful = attempts.filter((a) => a.status === "succeeded");
    assert.deepEqual(successful.map((a) => a.tool_execution.tool_name).sort(), ["read", "write"]);
    assert.equal(attempts.filter((a) => a.status === "failed").length, 3);
    const body = { action: "continue", ...expected(run, run), expected_version: run.version };
    const key = randomUUID();
    const resume = () => client.post(runPath(task) + "/resume", body, key, 202, etag(run.version));
    const ack = schema("RunAccepted", await resume());
    assert.equal(ack.run_id, run.id);
    assert.equal(ack.generation, run.generation);
    // Acceptance can still carry the paused status until the newly queued owner claims it.
    const complete = await wait(client, runPath(task), (r) => r.version > ack.version && final(r));
    assert.equal(complete.status, "succeeded", complete.reason);
    assert.equal(complete.turn_id, run.turn_id);
    assert.equal(complete.thread_id, run.thread_id);
    assert.equal(complete.generation, run.generation);
    assert.deepEqual(await resume(), ack);
    assert.deepEqual(await tools(client, task), attempts);
    const changes = schema("RunChanges", await client.get(runPath(task) + "/changes"));
    assert.deepEqual(
      changes.files.map((f) => f.path),
      ["note.txt"],
    );
    assert.equal(await readFile(join(folder, "note.txt"), "utf8"), originalNote);
    assert.equal(src.after.length, 1);
    const retained = src.after[0].messages.filter((m) => m.role === "tool");
    assert.equal(retained.length, 5);
    assert.match(JSON.stringify(retained), /Signed edition 11/);
  });
});

test("historical detail distinguishes checkpoint file evidence from the current preview", async (t) => {
  const src = await source(t);
  const { task, run, point, points } = src;
  await src.start(async (client) => {
    const last = points.find((c) => c.position === "complete");
    const earlier = schema("CheckpointDetails", await client.get(paths(task, run, point)));
    const finalDetails = schema("CheckpointDetails", await client.get(paths(task, run, last)));
    assert.deepEqual(earlier.paths, []);
    assert.deepEqual(finalDetails.paths, ["note.txt"]);
    const key = randomUUID();
    const review = schema("ResumePreview", await preview(client, src, key));
    assert.deepEqual(await preview(client, src, key), review);
    assert.equal(review.session_id, task.session.id);
    assert.equal(review.source_run_id, run.id);
    assert.equal(review.source_version, run.version);
    assert.deepEqual(review.checkpoint_ref, point.checkpoint_ref);
    assert.equal(review.working_copy_id, task.session.working_copy_id);
    assert.equal(review.filesystem_action, "keep_current_copy");
    assert.deepEqual(review.changed_paths, ["note.txt"]);
    assert.deepEqual(
      review.file_differences.map((v) => v.path),
      ["note.txt"],
    );
    assert.ok(review.prior_operation_ids.length > 0);
    assert.deepEqual(
      review.prior_operation_ids,
      review.side_effects.map((o) => o.id),
    );
  });
  assert.equal(src.after.length, 0);
});

test("a second session in the same workspace cannot inspect or claim another run's checkpoint", async (t) => {
  const src = await source(t, { later: () => answer("Unrelated session.") });
  await src.start(async (client) => {
    const other = await begin(client, "Start another session.", {
      workspace_id: src.workspace_id,
      execution_mode: "isolated",
    });
    const run = await result(client, other);
    assert.equal(run.status, "succeeded");
    assert.notEqual(run.session_id, src.task.session.id);
    const foreign = await client.get(paths(other, src.run, src.point), { status: 404 });
    assert.equal(foreign.error.code, "resource_not_found");
    const denied = await preview(client, { ...src, task: other, run }, undefined, 410);
    assert.doesNotMatch(JSON.stringify(denied), /report\.txt|note\.txt|Signed edition/);
    const own = await preview(client, src);
    const otherPoint = (await checkpoints(client, other)).at(-1);
    const mismatch = await confirm(client, { task: other, run, point: otherPoint }, own, undefined, 404);
    assert.equal(mismatch.error.code, "resource_not_found");
    assert.equal((await client.get(sessionPath(other) + "/runs")).items.length, 1);
  });
  assert.equal(src.after.length, 1);
});

test("an expired preview cannot be confirmed even though the selected file is unchanged", async (t) => {
  const src = await source(t);
  await src.start(async (client) => {
    await client.patch("/service/settings", { forks: { preview_ttl_seconds: 1 } });
    const previewed = await preview(client, src);
    const expires = Date.parse(previewed.expires_at);
    assert.equal(expires - Date.parse(previewed.created_at), 1000);
    await sleep(Math.max(0, expires - Date.now()) + 25);
    const rejected = await confirm(client, src, previewed, undefined, 410);
    assert.equal(rejected.error.code, "preview_expired");
    assert.deepEqual(await client.get(runPath(src.task)), src.run);
  });
  assert.equal(src.after.length, 0);
});

test("an edited file invalidates the preview without overwriting the new file or launching another run", async (t) => {
  const src = await source(t);
  await src.start(async (client) => {
    const review = await preview(client, src);
    const tampered = { ...review, impact_digest: "sha256:" + "f".repeat(64) };
    await confirm(client, src, tampered, undefined, 409);
    await writeFile(join(src.folder, "note.txt"), "Newer local edit.\n");
    await confirm(client, src, review, undefined, 409);
    assert.notEqual((await preview(client, src)).impact_digest, review.impact_digest);
    assert.equal(await readFile(join(src.folder, "note.txt"), "utf8"), "Newer local edit.\n");
    assert.deepEqual(
      (await client.get(sessionPath(src.task) + "/runs")).items.map((item) => item.id),
      [src.run.id],
    );
  });
  assert.equal(src.after.length, 0);
});

test("a new read grant invalidates old consent and replay stays inside the historical message boundary", async (t) => {
  const src = await source(t, {
    later: (_data, i) => (i === 1 ? tool("read", { path: "note.txt" }) : answer("Read the saved draft.")),
  });
  const { task, run, point } = src;
  const review = await src.start(async (client) => {
    const outdated = await preview(client, src);
    await client.patch(sessionPath(task), { permission_level: permission });
    await confirm(client, src, outdated, undefined, 409);
    return preview(client, src);
  });
  const key = randomUUID();
  const accepted = await src.start(async (client) => {
    const ack = schema("RunAccepted", await confirm(client, src, review, key));
    const next = await finished(client, ack.run_id);
    assert.equal(next.status, "succeeded", next.reason);
    assert.notEqual(next.id, run.id);
    assert.notEqual(next.turn_id, run.turn_id);
    assert.notEqual(next.thread_id, run.thread_id);
    assert.equal(next.origin_run_id, run.id);
    assert.equal(next.session_id, run.session_id);
    assert.equal(next.harness_mode, run.harness_mode);
    assert.deepEqual(next.pending_approval_ids, []);
    assert.equal((await client.get("/runs/" + next.id + "/changes")).total, 0);
    assert.deepEqual(await client.get(runPath(task)), run);
    const recorded = (await messages(client, task)).filter((m) => m.turn_id === next.turn_id && m.role === "user");
    assert.equal(recorded.length, 1);
    assert.equal(src.after.length, 2);
    assert.ok(src.after.every((request) => !names(request).has("write") && !names(request).has("edit")));
    const history = JSON.stringify(src.after[0].messages);
    assert.match(history, /historical_observation/);
    assert.match(history, /Signed edition 11/);
    assert.doesNotMatch(history, /Draft edition 11|Complete at the original boundary/);
    assert.match(JSON.stringify(src.after[1].messages.at(-1)), /Draft edition 11/);
    return ack;
  });
  await src.start(async (client) => {
    assert.deepEqual(await confirm(client, src, review, key), accepted);
    const page = schema("RunPage", await client.get(sessionPath(task) + "/runs"));
    assert.deepEqual(new Set(page.items.map((r) => r.id)), new Set([run.id, accepted.run_id]));
    assert.deepEqual(await client.get(runPath(task)), run);
    const retained = await checkpoints(client, task);
    assert.ok(retained.some((p) => p.checkpoint_ref.checkpoint_id === point.checkpoint_ref.checkpoint_id));
  });
  assert.equal(src.after.length, 2);
});

test("replay cannot elevate the source permission or cross into a sibling directory", async (t) => {
  const src = await source(t, {
    readOnly: true,
    later: (_data, i) => (i === 1 ? tool("read", { path: "../other.txt" }) : answer("The sibling is inaccessible.")),
  });
  await writeFile(join(src.folder, "..", "other.txt"), "Private sibling marker");
  await src.start(async (client) => {
    await client.patch(sessionPath(src.task), { permission_level: "workspace_full" });
    const review = await preview(client, src);
    const accepted = await confirm(client, src, review);
    const next = await finished(client, accepted.run_id);
    assert.equal(next.status, "succeeded", next.reason);
    assert.equal(src.after.length, 2);
    assert.ok(src.after.every((request) => !names(request).has("write") && !names(request).has("edit")));
    assert.match(JSON.stringify(src.after.at(-1).messages.at(-1)), /outside the admitted file scope/);
    assert.doesNotMatch(JSON.stringify(src.after), /Private sibling marker/);
    const attempts = (await client.get("/runs/" + next.id + "/attempts")).items.filter((a) => a.kind === "tool");
    assert.deepEqual(
      attempts.map((t) => t.status),
      ["failed"],
    );
    assert.equal((await client.get("/runs/" + next.id + "/changes")).total, 0);
    assert.deepEqual(await readdir(src.folder), ["report.txt"]);
  });
});
