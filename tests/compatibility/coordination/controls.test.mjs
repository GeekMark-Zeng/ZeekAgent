import test from "node:test";
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import inventory from "../../../evals/scenarios/stock.json" with { type: "json" };
import {
  answer,
  barrier,
  configure,
  conversations,
  detail,
  finished,
  inspectPolicy,
  install,
  launch,
  local,
  modelName,
  objective,
  objectives,
  plan,
  planned,
  register,
  row,
  say,
  schema,
  tasks,
  update,
} from "./scenario.mjs";

function hold(client, task, action, epoch, options) {
  return update(
    client,
    tasks + "/" + task.id + "/" + action,
    epoch,
    task.version,
    {
      objective_id: task.objective_id,
      session_id: task.session_id,
      run_id: task.run_id,
    },
    options,
  );
}

async function staged(run, readOnly = false) {
  const prompt = (folder) => 'Inspect files in "' + folder + '"' + (readOnly ? ", read-only." : ".");
  await local(
    (_, count, folder) => answer(plan(prompt(folder), folder)),
    async (client, { folder, endpoint, calls }) => {
      const epoch = await install(client, endpoint);
      const workspace = await register(client, folder);
      const text = prompt(folder);
      const path = await objective(client, epoch, text, {
        execution_settings: { model_ref: modelName, permission_level: "workspace_full" },
      });
      const goal = await planned(client, path);
      assert.equal(goal.planning.status, "proposed");
      assert.equal(goal.unassigned_required, 0);
      const task = await detail(client, goal.id);
      await run({ client, text, path, goal, task, workspace, epoch, url: tasks + "/" + task.id });
      assert.equal(calls.length, 1);
    },
  );
}

test("the plan assigns a signed owner but does not issue a session before dispatch opt-in", () =>
  staged(async ({ client, text, path, workspace, goal }) => {
    assert.equal(goal.work_item_count, 1);
    const claim = row(await client.get(path + "/requirements"));
    assert.equal(claim.text, text);
    assert.equal(claim.participants[0].workspace_id, workspace.id);
    assert.deepEqual((await client.get("/sessions")).items, []);
    const job = schema("Job", await client.get("/jobs/" + goal.planning.job_id));
    assert.equal(job.result.usage.total_tokens, 25);
  }));

test("missing a substantive original requirement prevents any dispatch", async () => {
  const first = (folder) => 'Read policy.md in "' + folder + '".';
  await local(
    (_, step, folder) => answer(plan(first(folder), folder)),
    async (client, { endpoint, folder, calls }) => {
      const epoch = await install(client, endpoint, true);
      await register(client, folder);
      const path = await objective(client, epoch, first(folder) + " Also verify the installation.");
      const goal = await planned(client, path);
      assert.equal(goal.planning.status, "blocked");
      assert.equal(goal.planning.reason, "source_acceptance_owner_missing");
      assert.equal(goal.work_item_count, 0);
      assert.deepEqual((await client.get("/sessions")).items, []);
      assert.equal(calls.length, 1);
    },
  );
});

test("one addressed work order in a new conversation cannot bind to a nonexistent current task", async () => {
  const recipient = "Warehouse-Blue";
  const header = inventory.dispatch.replace("<workspace>", recipient);
  const text = header + inventory.prompt;
  const decision = {
    kind: "delegate",
    authorization: header.trim(),
    destination: "current",
    plan: plan(text, recipient, "Implement and test local inventory"),
  };
  await local(
    () => answer({ decision }),
    async (client, { folder, endpoint, calls }) => {
      const epoch = await install(client, endpoint);
      const registered = await register(client, folder, recipient);
      const turn = await say(client, epoch, text);
      assert.equal(turn.status, "delegated");
      const goal = await planned(client, objectives + "/" + turn.objective_id);
      assert.equal(goal.work_item_count, 1);
      assert.equal(goal.unassigned_required, 0);
      const task = await detail(client, turn.objective_id);
      assert.equal(task.workspace_id, registered.id);
      assert.ok(!task.run_id);
      assert.equal(calls.length, 1);
      assert.equal((await client.get("/sessions")).items.length, 0);
    },
  );
});

test("an invalid planning document is distinguished from a user intent clarification", async () => {
  const text = "Please implement local reporting.";
  await local(
    () => answer({ decision: { kind: "delegate", authorization: text, destination: "new", plan: {} } }),
    async (client, { endpoint }) => {
      const epoch = await install(client, endpoint, true);
      const turn = await say(client, epoch, text);
      assert.equal(turn.status, "clarify");
      assert.equal(turn.reason, "invalid_planning_response");
      assert.doesNotMatch(turn.reply, /keep discussing/);
      assert.deepEqual((await client.get(objectives)).items, []);
    },
  );
});

test("a model cannot turn an ambiguous chat request into a new mandate", async () => {
  const text = "Continue";
  const decision = { kind: "delegate", authorization: text, destination: "new", plan: plan(text, "Other") };
  await local(
    () => answer({ decision }),
    async (client, { endpoint, calls }) => {
      const epoch = await install(client, endpoint, true);
      const turn = await say(client, epoch, text);
      assert.equal(turn.status, "clarify");
      const chat = await client.get(conversations + "/" + turn.conversation_id + "?include_activity=true");
      assert.deepEqual(
        chat.unread.map((marker) => marker.message_id),
        ["reply-" + turn.id],
      );
      assert.deepEqual((await client.get(objectives)).items, []);
      assert.equal(calls.length, 1);
    },
  );
});

test("ambiguous workspace names require selection from the frozen candidate list", async () => {
  const text = "Check the manifest under project.";
  await local(
    () => answer(plan(text, "project")),
    async (client, { endpoint, calls, root }) => {
      const epoch = await install(client, endpoint);
      for (const name of ["Origin", "Destination"]) {
        const path = join(root, name, "project");
        await mkdir(path, { recursive: true });
        await register(client, path);
      }
      const path = await objective(client, epoch, text);
      assert.equal((await planned(client, path)).work_item_count, 0);
      const target = path + "/target-resolutions";
      const choice = row(schema("HyperTargetPage", await client.get(target)));
      assert.equal(choice.state, "needs_choice");
      assert.equal(choice.candidates.length, 2);
      const select = (text, status) =>
        update(client, target + "/" + choice.id + "/answer", epoch, choice.version, { text }, { status });
      await select("project", 422);
      const selected = schema("HyperTargetResolution", await select("2", 200));
      assert.equal(selected.workspace.id, choice.candidates[1].id);
      await select("1", 412);
      assert.equal((await client.get(path)).work_item_count, 1);
      assert.equal(calls.length, 1);
    },
  );
});

for (const [action, expected] of [
  ["pause", "paused"],
  ["detach", "detached"],
  ["stop", "stopped"],
]) {
  test(action + " fences a stale task without consuming a slot", () =>
    staged(async ({ client, epoch, task, url }) => {
      const perform = () => hold(client, task, action, epoch, { id: "original" });
      const receipt = schema("HyperTaskControlReceipt", await perform());
      assert.deepEqual(await perform(), receipt);
      await hold(client, task, action, epoch, { status: 412 });
      await configure(client, { dispatch_enabled: true });
      const current = await client.get(url);
      assert.equal(current.state, expected);
      assert.ok(!current.run_id);
      assert.equal((await client.capacity()).managed_reserved, 0);
      await configure(client, { dispatch_enabled: false });
      await hold(client, current, "resume", epoch, { status: action === "pause" ? 202 : 409 });
      assert.equal((await client.get(url)).state, action === "pause" ? "ready" : expected);
    }),
  );
}

test("priority belongs to the same objective and task version", () =>
  staged(async ({ client, epoch, task, url }) => {
    const prioritize = (id, status) =>
      update(
        client,
        url + "/priority",
        epoch,
        task.version,
        { objective_id: id, priority: "urgent" },
        { method: "PATCH", status },
      );
    await prioritize("other", 409);
    schema("HyperTaskPriorityReceipt", await prioritize(task.objective_id, 200));
    assert.equal((await client.get(url)).priority, "urgent");
    await prioritize(task.objective_id, 412);
  }));

test("a pending task cannot exceed a read-only source or a stale settings revision", () =>
  staged(async ({ client, epoch, task, url }) => {
    const write = (delta, status) =>
      update(
        client,
        url + "/execution-settings",
        epoch,
        task.settings_revision,
        {
          control_epoch: task.control_epoch,
          objective_control_epoch: task.objective_control_epoch,
          expected_run_id: task.run_id,
          ...delta,
        },
        { method: "PATCH", status },
      );
    await write({ permission_level: "full" }, 403);
    await write({ permission_level: "workspace_full" }, 403);
    await write({ expected_run_id: "other", model_ref: modelName }, 409);
    const response = schema(
      "HyperTaskSettingsReceipt",
      await write({ permission_level: "workspace_readonly" }, 200),
    );
    assert.equal(response.requested_settings.permission_level, "workspace_readonly");
    await write({ permission_level: "workspace_readonly" }, 412);
  }, true));

test("resuming a paused assignment publishes the completed review without another model call", async () => {
  const pending = barrier();
  await local(
    async (data, step, folder) => {
      if (step === 2) await pending.pause();
      return inspectPolicy(data, folder);
    },
    async (client, ctx) => {
      let order;
      try {
        order = await launch(client, ctx);
        await pending.start();
        await hold(client, order.task, "pause", order.epoch);
      } finally {
        pending.release();
      }
      const { task, taskPath, path, epoch } = order;
      assert.equal((await finished(client, task.run_id)).status, "succeeded");
      const settled = schema("HyperTaskDetail", await client.get(taskPath));
      assert.equal(settled.execution.delivery.verification_status, "completed");
      assert.ok(!(await client.get(path)).completion);
      await hold(client, settled, "resume", epoch);
      assert.equal((await client.get(path)).completion.outcome_count, 1);
      assert.equal(ctx.calls.length, 5);
    },
  );
});
