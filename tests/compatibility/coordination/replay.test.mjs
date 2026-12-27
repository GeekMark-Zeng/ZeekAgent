import test from "node:test";
import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import {
  answer,
  barrier,
  decisions,
  finished,
  hyper,
  inspectPolicy,
  install,
  launch,
  local,
  modelName,
  names,
  objective,
  plan,
  planned,
  planning,
  register,
  reviewing,
  row,
  scenario,
  schema,
  scope,
  tasks,
  tool,
  update,
  wait,
} from "./scenario.mjs";

const input = (text) => ({ content_blocks: [{ type: "text", text }] });
const etag = (revision) => ({ etag: '"' + revision + '"' });
const session = (run) => "/sessions/" + run.session_id;

function judge(data, path, fact) {
  if (data.messages.at(-1).role !== "tool") return tool("read_file", { path });
  return tool("submit_verification", {
    observations: decisions(data).map((part) => ({
      criterion_id: part.criterion_id,
      finding: fact,
      citations: [{ path, quote: fact }],
    })),
  });
}

async function replay(client, before, checkpoint, assignment = 0) {
  const path = "/runs/" + before.id;
  const expected = { expected_generation: before.generation, checkpoint_ref: checkpoint.checkpoint_ref };
  const preview = await client.post(path + "/resume-previews", expected, undefined, 201, etag(before.version));
  const accepted = await client.post(
    path + "/resume",
    {
      ...expected,
      action: "replay",
      expected_version: before.version,
      preview_id: preview.id,
      impact_digest: preview.impact_digest,
    },
    undefined,
    202,
    etag(before.version),
  );
  const actual = await finished(client, accepted.run_id);
  assert.equal(actual.status, "succeeded");
  assert.equal(actual.execution_limit.work_item_id, before.execution_limit.work_item_id);
  assert.equal(actual.execution_limit.permission_level, "workspace_readonly");
  const users = (await client.get(session(before) + "/messages")).items.filter(
    (m) => m.role === "user" && m.turn_id === actual.turn_id,
  );
  assert.deepEqual(
    users.flatMap((m, i) => (m.source_ids.length ? [i] : [])),
    [assignment],
  );
  return users.flatMap((m) => m.content_blocks.filter((b) => b.type === "text").map((b) => b.text));
}

for (const boundary of [1, 2]) {
  test("a managed replay restores exactly the first " + boundary + " recorded answer(s)", async () => {
    const fact = "The manifest records region Central and edition Blue as available options.";
    const prompts = ["Which region?", "Which edition?"];
    const instruction = (folder) => 'Report the selected region and edition for "' + folder + '".';
    await local(
      (data, _, folder) => {
        if (planning(data)) return answer(plan(instruction(folder), folder));
        const keep = scope(data);
        if (keep) return keep;
        if (reviewing(data)) return judge(data, "policy.md", fact);
        if (data.tools?.length && prompts.length) return tool("ask_user", { prompt: prompts.shift() });
        return answer("Selection recorded.");
      },
      async (client, { endpoint, folder }) => {
        const epoch = await install(client, endpoint, true);
        await writeFile(join(folder, "policy.md"), fact);
        await register(client, folder);
        const path = await objective(client, epoch, instruction(folder), {
          execution_settings: {
            permission_level: "workspace_readonly",
            harness_mode: "standard",
            model_ref: modelName,
            verification_strategy: "standard",
          },
        });
        const goal = await planned(client, path);
        const task = row(
          await wait(client, tasks + "?objective_id=" + goal.id, (p) => p.items[0]?.state === "dispatched"),
        );
        const details = await client.get(tasks + "/" + task.id);
        const run = "/runs/" + details.run_id;
        const points = session(details) + "/checkpoints";
        const replies = ["Picked Central", "Picked Blue"];
        let progress = await finished(client, details.run_id);
        const checkpoints = [];
        for (const text of replies) {
          assert.equal(progress.status, "waiting_input");
          const pending = (await client.get(run + "/questions")).items.find((q) => q.status === "pending");
          await client.post(
            run + "/inputs",
            {
              kind: "answer",
              question_id: pending.id,
              expected_generation: progress.generation,
              input: input(text),
            },
            undefined,
            202,
            etag(progress.version),
          );
          const old = progress.version;
          progress = await wait(client, run, async (item) => {
            if (item.version <= old) return false;
            if (item.status !== "waiting_input")
              return ["succeeded", "cancelled", "failed", "recovery_required"].includes(item.status);
            return (await client.get(run + "/questions")).items.some(
              (q) => q.id !== pending.id && q.status === "pending",
            );
          });
          checkpoints.push((await client.get(points)).items[0]);
        }
        assert.equal(progress.status, "succeeded");
        const history = await replay(client, progress, checkpoints[boundary - 1]);
        assert.deepEqual(history, [instruction(folder), ...replies.slice(0, boundary)]);
      },
    );
  });
}

test("loss of a frozen agent binding blocks continuation after restart", () =>
  scenario(
    (data, _, folder) => inspectPolicy(data, folder),
    async (ctx) => {
      let shipment;
      await ctx.restart(async (client) => {
        shipment = await launch(client, ctx, { permission_level: "workspace_full" });
        assert.equal((await finished(client, shipment.task.run_id)).status, "succeeded");
      });
      // Alter only this stopped test profile to simulate interrupted recovery.
      const { task, taskPath } = shipment;
      const db = new DatabaseSync(join(ctx.profile, "native.sqlite3"));
      try {
        const result = db
          .prepare(
            "UPDATE zeek_config_snapshots SET snapshot_json=json_remove(snapshot_json,'$.agent_binding') " +
              "WHERE id=(SELECT config_snapshot_id FROM zeek_runs WHERE id=?) AND json_type(snapshot_json,'$.agent_binding')='object'",
          )
          .run(task.run_id);
        assert.equal(result.changes, 1);
      } finally {
        db.close();
      }
      const before = ctx.calls.length;
      await ctx.restart(async (client) => {
        await client.post(
          session(task) + "/turns",
          {
            development_id: task.development_id,
            development_action: "continue",
            input: input("Check again."),
          },
          undefined,
          503,
        );
        assert.equal((await client.get(taskPath)).run_id, task.run_id);
        assert.equal(ctx.calls.length, before);
      });
    },
  ));

async function adoption({ live = true, mode = "sim", stale = false }, run) {
  const original = "Inspect the inventory guide.";
  const instruction = (folder) => 'Continue the previous task in "' + folder + '" and verify the inventory rules.';
  const fact = "Inventory is public.";
  const pending = barrier();
  let held = false;
  return local(
    async (data, _, folder) => {
      if (systemTitle(data)) return answer("Conversation overview");
      if (planning(data)) return answer(plan(instruction(folder), folder));
      if (reviewing(data)) return judge(data, "guide.txt", fact);
      const last = data.messages.at(-1);
      if (last.content === "Summarize the task.") return answer(fact);
      if (live && !held) {
        held = true;
        await pending.pause();
      }
      if (last.role !== "tool") return tool(names(data).has("read") ? "read" : "read_file", { path: "guide.txt" });
      return answer(fact);
    },
    async (client, { endpoint, folder, calls }) => {
      const epoch = await install(client, endpoint, true);
      await writeFile(join(folder, "guide.txt"), fact);
      const workspace = await register(client, folder);
      const first = await client.post(
        "/sessions",
        {
          workspace_id: workspace.id,
          model_ref: modelName,
          harness_mode: mode,
          input: input(original),
          permission_level: "workspace_readonly",
          execution_mode: "trusted_local",
        },
        undefined,
        201,
      );
      const runId = first.run.run_id;
      let before, target, path, choices;
      try {
        if (live) await pending.start();
        else assert.equal((await finished(client, runId)).status, "succeeded");
        before = await client.get("/runs/" + runId);
        target = await objective(client, epoch, instruction(folder), {
          execution_settings: { permission_level: "full", verification_strategy: "goal" },
        });
        assert.equal((await planned(client, target)).planning.status, "proposed");
        const selected = row(await client.get(target + "/target-resolutions"));
        assert.ok(selected.existing_task_required && !selected.work_item_id);
        choices = hyper + "/adoption-candidates?resolution_id=" + selected.id;
        const source = row(schema("HyperAdoptionPage", await client.get(choices)));
        assert.equal(source.run_id, runId);
        const selection = await update(
          client,
          target + "/adoptions",
          epoch,
          selected.version,
          {
            run_id: source.run_id,
            resolution_id: selected.id,
            source_version: stale ? "changed" : source.source_version,
          },
          { status: stale ? 409 : 200 },
        );
        if (stale) {
          assert.deepEqual((await client.get(tasks)).items, []);
          assert.equal((await client.get("/sessions")).items.length, 1);
          return;
        }
        path = tasks + "/" + schema("HyperTargetResolution", selection).work_item_id;
        if (live) assert.ok(!(await client.get("/runs/" + runId)).execution_limit);
      } finally {
        pending.release();
      }
      const result = await finished(client, runId);
      assert.equal(result.status, "succeeded");
      const task = await wait(client, path, (item) => item.closure === "completed");
      assert.equal(task.session_id, before.session_id);
      assert.equal(task.development_id, before.development_id);
      assert.equal(task.run_permission, "workspace_readonly");
      assert.equal(task.permission_ceiling, "workspace_readonly");
      if (live) {
        assert.equal(result.execution_limit.work_item_id, task.id);
        assert.equal(task.run_id, before.id);
        assert.ok(result.generation > before.generation);
        assert.equal(result.config_digest, before.config_digest);
      } else {
        assert.notEqual(task.run_id, before.id);
        assert.equal(task.execution.verification_strategy, "standard");
        assert.deepEqual(result, before);
        assert.deepEqual((await client.get(choices)).items, []);
        assert.equal((await client.get("/sessions")).items.length, 1);
      }
      if (run)
        await run(client, { task, path, target, calls, epoch, result, thread: [original, instruction(folder)] });
    },
  );
}
function systemTitle(data) {
  return JSON.stringify(data.messages[0]).includes("conversation title");
}

test("stale adoption never changes ownership or opens a second session", () =>
  adoption({ live: false, stale: true }));
test("settled adoption keeps the original read-only policy and creates one follow-up run", () =>
  adoption({ live: false }));

for (const mode of ["standard", "sim"]) {
  test("a live " + mode + " assignment waits for the in-flight call before taking ownership", () =>
    adoption({ mode }, async (client, { task, path, target, calls, thread }) => {
      assert.equal((await client.get(path + "/instructions")).items.length, 1);
      assert.ok(
        calls.some((request) => {
          const messages = request.messages.filter((m) => m.role === "user");
          return thread.every((text) =>
            messages.some((m) => JSON.stringify(m.content).includes(JSON.stringify(text).slice(1, -1))),
          );
        }),
      );
      const page = await client.get(hyper + "/notifications?include_execution_summaries=true");
      const published = page.items.filter((item) => item.purpose === "final");
      assert.ok(!page.items.some((item) => item.purpose === "blocked"));
      const state = await client.get(target);
      assert.equal(state.closure, "completed");
      if (mode === "sim") {
        assert.ok(!state.completion);
        assert.deepEqual(published, []);
        const summary = row({ items: page.items.filter((item) => item.purpose === "execution_summary") });
        assert.equal(summary.execution_summary[0].verification_status, "not_applicable");
      } else {
        assert.ok(state.completion.id);
        assert.equal(published.length, 1);
      }
      assert.ok(task.session_id);
    }),
  );
}

test("replaying a live adoption twice never duplicates its private prefix or attribution", () =>
  adoption({}, async (client, { path, result, thread }) => {
    const points = session(result) + "/checkpoints";
    const first = await replay(client, result, (await client.get(points)).items[0], 1);
    assert.deepEqual(first, thread);
    const source = (await client.get(path)).run_id;
    assert.notEqual(source, result.id);
    const actual = await client.get("/runs/" + source);
    assert.deepEqual(await replay(client, actual, (await client.get(points)).items[0], 1), first);
  }));

function control(client, epoch, task, action) {
  return update(client, tasks + "/" + task.id + "/" + action, epoch, task.version, {
    objective_id: task.objective_id,
    session_id: task.session_id,
    run_id: task.run_id,
  });
}

test("detaching a completed adoption keeps its original restrictions and instruction history", () =>
  adoption({}, async (client, { epoch, path, task, result }) => {
    const original = await client.get(path + "/instructions");
    await control(client, epoch, task, "detach");
    const after = await client.get(path);
    assert.equal(after.management_state, "detached");
    assert.equal(after.run_permission, "workspace_readonly");
    assert.deepEqual(await client.get(path + "/instructions"), original);
    assert.deepEqual((await client.get("/runs/" + result.id)).execution_limit, result.execution_limit);
  }));

for (const stopped of [true, false]) {
  test(
    "a fork " + (stopped ? "refuses a revoked source" : "continues an active source") + " on the same model",
    () =>
      adoption({}, async (client, { epoch, task, result, calls }) => {
        const path = session(result);
        const anchor = (await client.get(path + "/messages")).items.findLast(
          (m) => m.role === "assistant" && m.status === "completed",
        );
        const preview = await client.post(
          path + "/fork-previews",
          {
            message_id: anchor.id,
            expected_message_version: anchor.version,
          },
          undefined,
          201,
        );
        const fork = await client.post(path + "/forks", {
          preview_id: preview.id,
          history_prefix_hash: preview.history_prefix_hash,
        });
        const job = await wait(
          client,
          fork.links.job.replace(/^\/api\/v1/, ""),
          (item) => !["running", "queued", "cancelling"].includes(item.status),
        );
        assert.equal(job.status, "succeeded");
        if (stopped) await control(client, epoch, task, "stop");
        const before = calls.length;
        const response = await client.post(
          fork.links.session.replace(/^\/api\/v1/, "") + "/turns",
          {
            input: input("Summarize the task."),
            model_ref: modelName,
            development_action: "new",
          },
          undefined,
          stopped ? 403 : 202,
        );
        if (stopped) {
          assert.equal(response.error.details.reason, "required_source_route_denied");
          assert.equal(calls.length, before);
        } else {
          assert.equal((await finished(client, response.run_id)).status, "succeeded");
          assert.ok(calls.length > before);
        }
      }),
  );
}
