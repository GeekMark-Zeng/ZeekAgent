// Explicit continuation of an interrupted terminal run must not behave like retry or replay.
import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import {
  answer,
  barrier,
  finished,
  inspectPolicy,
  launch,
  local,
  names,
  planning,
  reviewing,
  schema,
  scope,
  tool,
  update,
  wait,
} from "../coordination/scenario.mjs";
import { reply } from "../providers/fixture.mjs";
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

const etag = (revision) => ({ etag: '"' + revision + '"' });
const first = "Saved at the interrupted boundary.\n";
const prompt = "Read the input manifest.txt, create draft.txt and inspect optional.txt before reporting.";

function post(client, source, status = 202, key, changes = {}) {
  const { task, stopped } = source;
  const body = {
    action: "continue",
    expected_generation: stopped.generation,
    expected_version: stopped.version,
    checkpoint_ref: stopped.checkpoint_ref,
    ...changes,
  };
  return client.post(runPath(task) + "/resume", body, key, status, etag(body.expected_version));
}

async function cancel(client, task, current) {
  return client.post(
    runPath(task) + "/cancel",
    {
      expected_version: current.version,
      expected_generation: current.generation,
    },
    undefined,
    202,
    etag(current.version),
  );
}

async function effects(client, task) {
  const operations = await client.get(runPath(task) + "/operations");
  assert.equal(operations.next_cursor, null);
  return operations.items.filter((op) => op.status === "succeeded");
}

async function prepare(t, kind, { files = true, workspaceBound = true, steer, blocker, earlierWrite } = {}) {
  const { folder, root, restart } = await project(t);
  const previous = process.env.GIT_CEILING_DIRECTORIES;
  process.env.GIT_CEILING_DIRECTORIES = root;
  t.after(() => {
    if (previous === undefined) delete process.env.GIT_CEILING_DIRECTORIES;
    else process.env.GIT_CEILING_DIRECTORIES = previous;
  });
  await writeFile(join(folder, "manifest.txt"), "Signed edition 7.\n");
  const gate = barrier();
  const tools = [];
  const original = "Initial draft.\n";
  const next = earlierWrite === "gap" ? "Edited outside the service.\n" : original;
  if (earlierWrite)
    tools.push(
      tool("write", { path: "previous.txt", content: "Original first turn.\n" }),
      tool("write", { path: "draft.txt", content: original }),
      answer("Created the previous note and initial draft."),
      tool("read", { path: "draft.txt" }),
    );
  if (files)
    tools.push(
      tool("read", { path: "manifest.txt" }),
      tool("write", {
        path: "draft.txt",
        content: first,
        ...(earlierWrite ? { expected_digest: "sha256:" + createHash("sha256").update(next).digest("hex") } : {}),
      }),
    );
  if (kind === "cancelled") for (let i = 0; i < 3; ++i) tools.push(tool("read", { path: "optional.txt" }));
  const later = [];
  let rejected = false;
  const fixture = await chat(t, async (input) => {
    if (blocker && JSON.stringify(input.messages).includes("Hold the other session.")) {
      await blocker.pause();
      return answer("Other session released.");
    }
    const selection = scope(input);
    if (selection) return selection;
    if (tools.length) return tools.shift();
    if (!rejected && kind !== "cancelled") {
      rejected = true;
      if (kind === "uncertain" || steer) await gate.pause();
      return reply(400, { error: { code: "invalid_value", message: "Rejected test request." } });
    }
    later.push(input);
    return answer("The saved draft was preserved.");
  });
  const saved = await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    if (blocker) await client.patch("/service/settings", { limits: { concurrent_runs: 1 } });
    const request = files ? prompt : "Please answer a direct question.";
    const task = await begin(
      client,
      earlierWrite ? "Create previous.txt with a note and draft.txt with a draft." : request,
      {
        workspace_id: workspaceBound ? await workspace(client, folder) : null,
        execution_mode: "isolated",
        permission_level: files ? "workspace_full" : "workspace_readonly",
      },
    );
    if (earlierWrite) {
      const completed = await result(client, task);
      assert.equal(completed.status, "succeeded", completed.reason);
      assert.equal(await readFile(join(folder, "previous.txt"), "utf8"), "Original first turn.\n");
      assert.equal(await readFile(join(folder, "draft.txt"), "utf8"), original);
      if (earlierWrite === "gap") await writeFile(join(folder, "draft.txt"), next);
      if (earlierWrite === "new grant") {
        await client.patch(sessionPath(task), { permission_level: "workspace_readonly" });
        await client.patch(sessionPath(task), { permission_level: "workspace_full" });
      }
      task.run = await client.post(sessionPath(task) + "/turns", {
        input: { content_blocks: [{ type: "text", text: request }] },
        model_ref: "controlled/fixture",
        development_action: "new",
        harness_mode: "sim",
      });
    }
    if (kind === "uncertain" || steer) {
      await gate.start();
      try {
        const current = await client.get(runPath(task));
        if (steer) {
          await client.post(
            runPath(task) + "/inputs",
            {
              kind: "steer",
              expected_generation: current.generation,
              input: { content_blocks: [{ type: "text", text: steer }] },
            },
            undefined,
            202,
            etag(current.version),
          );
        } else {
          await cancel(client, task, current);
          await result(client, task);
        }
      } finally {
        gate.release();
      }
    }
    let stopped = await result(client, task);
    if (kind === "cancelled") {
      assert.equal(stopped.status, "paused", stopped.reason);
      await cancel(client, task, stopped);
      stopped = await result(client, task);
    }
    fixture.check();
    assert.equal(stopped.status, kind === "uncertain" ? "recovery_required" : kind, stopped.reason);
    assert.equal(stopped.checkpoint_sync, "confirmed");
    assert.ok(stopped.checkpoint_ref);
    if (files) assert.equal(await readFile(join(folder, "draft.txt"), "utf8"), first);
    assert.equal(tools.length, 0);
    const prior = await effects(client, task);
    const ids = (await messages(client, task)).map((m) => m.id);
    return { task, stopped, prior, ids };
  });
  return { ...saved, later, restart, folder, fixture };
}

for (const kind of ["failed", "cancelled"]) {
  test(kind + " can continue once after restart without repeating the retained write", async (t) => {
    const src = await prepare(t, kind);
    const { task, stopped, later, restart, folder, prior, ids } = src;
    const key = randomUUID();
    assert.ok(prior.some((op) => op.normalized_action.tool === "write_file"));
    const accepted = await restart(async (client) => {
      assert.deepEqual(await client.get(runPath(task)), stopped);
      assert.equal(later.length, 0);
      const ack = schema("RunAccepted", await post(client, src, 202, key));
      assert.equal(ack.run_id, stopped.id);
      assert.equal(ack.turn_id, stopped.turn_id);
      assert.equal(ack.generation, stopped.generation);
      const end = await wait(client, runPath(task), (run) => run.version > ack.version && final(run));
      assert.equal(end.status, "succeeded", end.reason);
      for (const identity of ["id", "generation", "thread_id", "development_id", "turn_id", "session_id"]) {
        assert.equal(end[identity], stopped[identity]);
      }
      const now = await effects(client, task);
      assert.ok(now.length > prior.length);
      for (const entry of prior)
        assert.deepEqual(
          now.find((op) => op.id === entry.id),
          entry,
        );
      assert.equal(now.filter((op) => op.normalized_action.tool === "write_file").length, 1);
      const kept = new Set((await messages(client, task)).map((m) => m.id));
      assert.ok(ids.every((id) => kept.has(id)));
      assert.equal(later.length, 1);
      assert.match(JSON.stringify(later[0].messages), /Signed edition 7/);
      assert.equal(await readFile(join(folder, "draft.txt"), "utf8"), first);
      return ack;
    });
    await restart(async (client) => {
      assert.deepEqual(await post(client, src, 202, key), accepted);
      assert.equal((await client.get(sessionPath(task) + "/runs")).items.length, 1);
      assert.equal(later.length, 1);
    });
  });
}

test("unknown provider effects block terminal continuation and cannot create a second request", async (t) => {
  const src = await prepare(t, "uncertain");
  await src.restart(async (client) => {
    await post(client, src, 409);
    assert.equal((await client.get(runPath(src.task))).status, "recovery_required");
    assert.equal(src.later.length, 0);
  });
});

test("changed project contents prevent explicit recovery even when the last write is unchanged", async (t) => {
  const src = await prepare(t, "failed");
  await writeFile(join(src.folder, "manifest.txt"), "An unreviewed edit.\n");
  await src.restart(async (client) => {
    const denial = await post(client, src, 409);
    assert.equal(denial.error.details.reason, "continuation_files_changed");
    assert.equal((await client.get(runPath(src.task))).status, "failed");
    assert.equal(await readFile(join(src.folder, "manifest.txt"), "utf8"), "An unreviewed edit.\n");
    assert.equal(src.later.length, 0);
  });
});

test("refreshing a change-set preview cannot authorize files edited after a failed run", async (t) => {
  const src = await prepare(t, "failed", { files: false });
  await writeFile(join(src.folder, "manifest.txt"), "A different release.\n");
  await src.restart(async (client) => {
    const session = await client.get(sessionPath(src.task));
    const path = "/working-copies/" + session.working_copy_id;
    const copy = await client.get(path);
    const ack = await client.post(
      path + "/changesets",
      { refresh_target_base: true },
      undefined,
      202,
      etag(copy.version),
    );
    const done = await wait(client, "/jobs/" + ack.job_id, (j) => ["succeeded", "failed"].includes(j.status));
    assert.equal(done.status, "succeeded");
    assert.notEqual((await client.get(path)).base_snapshot_id, copy.base_snapshot_id);
    const denial = await post(client, src, 409);
    assert.equal(denial.error.details.reason, "continuation_files_changed");
    assert.equal(src.later.length, 0);
  });
});

test("terminal continuation cannot drift to another checkpoint, version or generation", async (t) => {
  const src = await prepare(t, "failed");
  await src.restart(async (client) => {
    const other = (await client.get(sessionPath(src.task) + "/checkpoints")).items.at(-1);
    assert.notDeepEqual(src.stopped.checkpoint_ref, other.checkpoint_ref);
    await post(client, src, 412, undefined, { expected_version: src.stopped.version - 1 });
    await post(client, src, 409, undefined, { expected_generation: src.stopped.generation + 1 });
    await post(client, src, 409, undefined, { checkpoint_ref: other.checkpoint_ref });
    await post(client, src, 409, undefined, { resume_values: { private: "Unverified answer" } });
    assert.deepEqual(await client.get(runPath(src.task)), src.stopped);
    assert.equal(src.later.length, 0);
  });
});

test("confirmed writes from an earlier turn remain valid without becoming changes on the resumed turn", async (t) => {
  const src = await prepare(t, "failed", { earlierWrite: true });
  await src.restart(async (client) => {
    const ack = await post(client, src);
    const end = await wait(client, runPath(src.task), (r) => r.version > ack.version && final(r));
    assert.equal(end.status, "succeeded", end.reason);
    assert.equal(src.later.length, 1);
    const changes = await client.get(runPath(src.task) + "/changes");
    assert.deepEqual(
      changes.files.map((change) => change.path),
      ["draft.txt"],
    );
    assert.equal(await readFile(join(src.folder, "previous.txt"), "utf8"), "Original first turn.\n");
    assert.equal(await readFile(join(src.folder, "draft.txt"), "utf8"), first);
  });
});

test("an external edit to an earlier turn's file cannot ride along with terminal recovery", async (t) => {
  const src = await prepare(t, "cancelled", { earlierWrite: true });
  await writeFile(join(src.folder, "previous.txt"), "Changed externally.\n");
  await src.restart(async (client) => {
    const denied = await post(client, src, 409);
    assert.equal(denied.error.details.reason, "continuation_files_changed");
    assert.equal(src.later.length, 0);
    assert.equal(await readFile(join(src.folder, "previous.txt"), "utf8"), "Changed externally.\n");
  });
});

test("matching the latest bytes cannot hide a gap between confirmed writes in separate turns", async (t) => {
  const src = await prepare(t, "failed", { earlierWrite: "gap" });
  await src.restart(async (client) => {
    const denied = await post(client, src, 409);
    assert.equal(denied.error.details.reason, "continuation_files_changed");
    assert.equal(src.later.length, 0);
    assert.equal(await readFile(join(src.folder, "draft.txt"), "utf8"), first);
  });
});

test("a reissued permission cannot inherit writes from a superseded grant", async (t) => {
  const src = await prepare(t, "failed", { earlierWrite: "new grant" });
  await src.restart(async (client) => {
    const denied = await post(client, src, 409);
    assert.equal(denied.error.details.reason, "earlier_turn_authority_changed");
    assert.equal(src.later.length, 0);
    assert.deepEqual(await client.get(runPath(src.task)), src.stopped);
  });
});

test("a later turn prevents reactivating a terminal execution", async (t) => {
  const src = await prepare(t, "failed");
  await src.restart(async (client) => {
    const turn = await client.post(sessionPath(src.task) + "/turns", {
      input: { content_blocks: [{ type: "text", text: "Give me a separate summary." }] },
      development_action: "continue",
      development_id: src.stopped.development_id,
      harness_mode: "sim",
    });
    await wait(client, "/runs/" + turn.run_id, final);
    const before = src.later.length;
    const denial = await post(client, src, 409);
    assert.equal(denial.error.code, "session_busy");
    assert.equal(src.later.length, before);
  });
});

test("a changed permission revision cannot reactivate the old writer", async (t) => {
  const src = await prepare(t, "cancelled");
  await src.restart(async (client) => {
    await client.patch(sessionPath(src.task), { permission_level: "workspace_readonly" });
    await post(client, src, 409);
    assert.equal((await client.get(runPath(src.task))).status, "cancelled");
    assert.equal(src.later.length, 0);
    assert.equal(await readFile(join(src.folder, "draft.txt"), "utf8"), first);
  });
});

test("a failed request applies pending user guidance once on the same generation", async (t) => {
  const steer = "Summarize the saved draft with marker Lime53. No edits.";
  const src = await prepare(t, "failed", { steer });
  const { task, stopped } = src;
  assert.equal(stopped.pending_input_ids.length, 1);
  await src.restart(async (client) => {
    const ack = await post(client, src);
    const completed = await wait(client, runPath(task), (r) => r.version > ack.version && final(r));
    assert.equal(completed.status, "succeeded", completed.reason);
    assert.equal(completed.generation, stopped.generation);
    assert.deepEqual(completed.pending_input_ids, []);
    const inputs = (await client.get(runPath(task) + "/inputs")).items;
    assert.deepEqual(
      inputs.map((r) => [r.id, r.status]),
      [[stopped.pending_input_ids[0], "applied"]],
    );
    assert.equal(src.later.length, 1);
    assert.match(JSON.stringify(src.later[0].messages), /Lime53/);
  });
});

test("a change between confirmation and worker claim prevents any new provider request", async (t) => {
  const blocker = barrier();
  const src = await prepare(t, "failed", { blocker });
  await src.restart(async (client) => {
    const other = await begin(client, "Hold the other session.");
    await blocker.start();
    let accepted;
    try {
      accepted = await post(client, src);
      await writeFile(join(src.folder, "manifest.txt"), "New local edit after confirmation.");
    } finally {
      blocker.release();
    }
    await result(client, other);
    const end = await wait(client, runPath(src.task), (r) => r.version > accepted.version && final(r));
    assert.equal(end.status, "failed", end.reason);
    assert.match(end.reason, /while continuation was queued/);
    assert.equal(src.later.length, 0);
    assert.equal(await readFile(join(src.folder, "draft.txt"), "utf8"), first);
    await post(client, { ...src, stopped: end }, 409);
  });
});

test("a model-only session can continue an explicitly rejected request without a workspace grant", async (t) => {
  const src = await prepare(t, "failed", { files: false, workspaceBound: false });
  await src.restart(async (client) => {
    const ack = await post(client, src);
    const end = await wait(client, runPath(src.task), (r) => r.version > ack.version && final(r));
    assert.equal(end.status, "succeeded", end.reason);
    assert.equal(src.later.length, 1);
    assert.equal(src.task.session.workspace_id, null);
    assert.equal((await client.get(runPath(src.task) + "/changes")).total, 0);
  });
});

async function managedFailure(run) {
  let step = 0;
  return local(
    (input, _, folder) => {
      if (planning(input)) return inspectPolicy(input, folder);
      const selection = scope(input);
      if (selection) return selection;
      if (++step === 1) return tool(names(input).has("read") ? "read" : "read_file", { path: "policy.md" });
      if (step === 2) return { rejectRequest: true };
      return answer("A signed manifest is required.");
    },
    async (client, ctx) => {
      const src = await launch(client, ctx, { verification_strategy: "standard" });
      const stopped = await finished(client, src.task.run_id);
      assert.equal(stopped.status, "failed", stopped.reason);
      assert.equal(step, 2);
      await run(client, { ...src, task: { run: src.task }, stopped }, () => step);
    },
  );
}

test("an active managed task continues within its original assignment", async () => {
  await managedFailure(async (client, src, count) => {
    const ack = await post(client, src);
    const end = await wait(client, runPath(src.task), (r) => r.version > ack.version && final(r));
    assert.equal(end.status, "succeeded", end.reason);
    assert.equal((await client.get(src.taskPath)).run_id, src.stopped.id);
    assert.equal(count(), 3);
    assert.equal((await effects(client, src.task)).filter((op) => op.normalized_action.tool === "read_file").length, 1);
  });
});

test("stopping a managed objective prevents continuation of a failed assignment", async () => {
  await managedFailure(async (client, src, count) => {
    const goal = await client.get(src.path);
    await update(client, src.path + "/stop", src.epoch, goal.version, {});
    const denial = await post(client, src, 409);
    assert.equal(denial.error.details.reason, "managed_assignment_superseded");
    assert.deepEqual(await client.get(runPath(src.task)), src.stopped);
    assert.equal(count(), 2);
  });
});

test("exhausted independent reviews cannot be reopened as a new verification round", async () => {
  let reviews = 0;
  await local(
    (input, _, folder) => {
      const selection = scope(input);
      if (selection) return selection;
      if (reviewing(input)) {
        reviews++;
        return { rejectRequest: true };
      }
      return inspectPolicy(input, folder);
    },
    async (client, ctx) => {
      const src = await launch(client, ctx);
      const stopped = await finished(client, src.task.run_id);
      assert.equal(stopped.status, "failed", stopped.reason);
      assert.equal(reviews, 2);
      const task = { run: src.task };
      const denial = await post(client, { task, stopped }, 409);
      assert.equal(denial.error.details.reason, "verification_already_decided");
      assert.deepEqual(await client.get(runPath(task)), stopped);
      assert.equal(reviews, 2);
    },
  );
});
