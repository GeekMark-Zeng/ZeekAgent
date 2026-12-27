import assert from "node:assert/strict";
import test from "node:test";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import {
  answer,
  body,
  decisions,
  detail,
  finished,
  hyper,
  inspectPolicy,
  install,
  launch,
  local,
  modelName,
  names,
  objectives,
  outcomes,
  plan,
  policyPrompt,
  register,
  reviewing,
  row,
  say,
  scenario,
  schema,
  system,
  tasks,
  tool,
  wait,
} from "./scenario.mjs";

async function order(client, turn) {
  assert.equal(turn.status, "delegated");
  await wait(client, objectives + "/" + turn.objective_id, (state) => state.closure === "completed", 14_000);
  return detail(client, turn.objective_id);
}

for (const mode of ["standard", "sim"]) {
  test("five turns preserve the original " + mode + " assignment until explicit separation", async () => {
    const issued = [];
    const fact = "Inventory is public.";
    function respond(data, _, folder) {
      const last = data.messages.at(-1);
      if (system(data).includes("You are HyperAgent")) {
        const { message } = body(last);
        if (message === "Hello") return answer({ decision: { kind: "reply", text: "Hello, how can I help?" } });
        if (message === "Continue")
          return answer({ decision: { kind: "clarify", text: "Which task do you mean?" } });
        const destination = message.includes("separate") || !issued.length ? "new" : "current";
        issued.push(message);
        return answer({
          decision: { kind: "delegate", authorization: message, destination, plan: plan(message, folder) },
        });
      }
      if (last.role !== "tool")
        return tool(names(data).has("read_file") ? "read_file" : "read", { path: "guide.txt" });
      if (reviewing(data)) {
        return tool("submit_verification", {
          observations: decisions(data).map((item) => ({
            criterion_id: item.criterion_id,
            finding: fact,
            citations: [{ path: "guide.txt", quote: fact }],
          })),
        });
      }
      return answer("The inventory rules are public.");
    }
    await local(respond, async (client, { folder, endpoint, calls }) => {
      await writeFile(join(folder, "guide.txt"), fact);
      const epoch = await install(client, endpoint, true);
      await register(client, folder);
      const settings = {
        model_ref: modelName,
        permission_level: "workspace_full",
        verification_strategy: "standard",
        harness_mode: mode,
      };
      const next = { ...settings, permission_level: "workspace_readonly", verification_strategy: "goal" };
      const greeting = await say(client, epoch, "Hello");
      assert.equal(greeting.status, "reply");
      const first = await say(client, epoch, 'Inspect guide.txt in "' + folder + '" and summarize it.', {
        chat: greeting.conversation_id,
        settings,
      });
      const base = await order(client, first);
      const goal = first.objective_id;
      const follow = await say(client, epoch, "Follow up on the current task and check the inventory wording.", {
        goal,
        settings: next,
      });
      assert.equal(follow.objective_id, goal);
      const updated = await order(client, follow);
      for (const key of ["id", "session_id", "development_id", "run_permission", "requested_settings"]) {
        assert.deepEqual(updated[key], base[key], key);
      }
      assert.notEqual(updated.run_id, base.run_id);
      const accepted = (await client.get(objectives + "/" + goal + "/requirements")).items;
      assert.equal(accepted.length, 2);
      assert.equal(updated.execution.harness_mode, mode);
      if (mode === "standard") assert.ok(accepted.every((r) => r.evidence.run_id === updated.run_id));
      else {
        assert.ok(accepted.every((r) => !r.evidence));
        assert.equal(updated.execution.delivery.verification_status, "not_applicable");
      }
      assert.equal(updated.execution.verification_strategy, "standard");
      assert.equal(updated.run_permission, "workspace_full");
      const path = tasks + "/" + updated.id;
      const instructions = await client.get(path + "/instructions?include_replies=true");
      assert.deepEqual(
        new Set(instructions.items.map((r) => r.source_input_id)),
        new Set([first.input_id, follow.input_id]),
      );
      const unclear = await say(client, epoch, "Continue", { goal, settings: next });
      assert.equal(unclear.status, "clarify");
      assert.equal((await client.get(objectives)).items.length, 1);
      const different = await say(client, epoch, 'Start a separate task to check guide.txt in "' + folder + '".', {
        goal,
        settings: next,
      });
      assert.notEqual(different.objective_id, goal);
      const fresh = await order(client, different);
      assert.equal(fresh.execution.verification_strategy, "goal");
      assert.equal(fresh.execution.harness_mode, "standard");
      assert.equal(fresh.execution.delivery.verification_status, "completed");
      assert.equal(fresh.run_permission, "workspace_readonly");
      assert.equal((await client.get(path)).run_id, updated.run_id);
      assert.equal((await client.get(objectives)).items.length, 2);
      assert.equal((await client.get(tasks)).items.length, 2);
      assert.equal(issued.length, 3);
      const sent = calls.length;
      await sleep(100);
      assert.equal(calls.length, sent);
    });
  });
}

const inspect = (data, _, folder) => inspectPolicy(data, folder);

test("a persisted instruction keeps the assigned permission, source receipt and result link", () =>
  scenario(inspect, async (ctx) => {
    let shipment;
    await ctx.restart(async (client) => {
      shipment = await launch(client, ctx, { permission_level: "workspace_full" });
      const run = await finished(client, shipment.task.run_id);
      assert.equal(run.execution_limit.permission_level, "workspace_readonly");
      assert.equal(run.execution_limit.work_item_id, shipment.task.id);
      assert.equal(run.harness_mode, "standard");
      assert.equal(run.status, "succeeded");
    });
    await ctx.restart(async (client) => {
      const { taskPath, task, path } = shipment;
      const record = row(
        schema("HyperInstructionPage", await client.get(taskPath + "/instructions?include_replies=true")),
      );
      assert.equal(record.text, policyPrompt(ctx.folder));
      assert.equal(record.reply.run_id, task.run_id);
      const source = hyper + "/sessions/" + task.session_id + "/instructions/" + record.message_id + "/source?";
      const params = new URLSearchParams({
        message_version: record.message_version,
        message_digest: record.message_digest,
      });
      const receipt = schema("HyperInstructionSource", await client.get(source + params));
      assert.equal(receipt.objective_id, task.objective_id);
      const page = await client.get("/sessions/" + task.session_id + "/messages?role=user");
      const delivered = row(schema("MessagePage", page));
      assert.equal(delivered.id, record.message_id);
      assert.deepEqual(delivered.source_ids, [receipt.input_id]);
      assert.equal(delivered.agent_name, "HyperAgent");
      assert.equal(delivered.content_digest, record.message_digest);
      assert.deepEqual(await client.get("/messages/" + delivered.id), delivered);
      params.set("message_version", String(record.message_version + 1));
      await client.get(source + params, { status: 404 });
      assert.equal((await client.get("/sessions")).items.length, 1);
      schema("HyperInputPage", await client.get(path + "/inputs"));
      assert.equal(ctx.calls.length, 5);
    });
  }));

for (const valid of [true, false]) {
  test(
    (valid ? "verified" : "fabricated") + " citations retain their delivery status across restarts",
    async () => {
      await scenario(
        (data, _, folder) => inspectPolicy(data, folder, valid),
        async (ctx) => {
          let target, saved;
          await ctx.restart(async (client) => {
            target = await launch(client, ctx);
            const run = await finished(client, target.task.run_id);
            assert.equal(run.status, valid ? "succeeded" : "failed");
            saved = schema("HyperObjectiveDetail", await client.get(target.path));
            assert.equal(saved.closure, valid ? "completed" : "open");
          });
          const prior = ctx.calls.length;
          await ctx.restart(async (client) => {
            const { path, task, taskPath } = target;
            const claim = schema("HyperRequirement", row(await client.get(path + "/requirements")));
            const url = hyper + "/notifications?include_stage_previews=true&include_event_position=true";
            const notice = schema("HyperNotificationPage", await client.get(url));
            const finals = notice.items.filter((n) => n.purpose === "final");
            assert.equal(finals.length, Number(valid));
            assert.deepEqual(await client.get(path), saved);
            schema("HyperTaskDetail", await client.get(taskPath));
            if (valid) {
              assert.equal(claim.state, "local_verified");
              assert.equal(claim.evidence.run_id, task.run_id);
              assert.equal(prior, 5);
              const page = await client.get(outcomes(path, saved.completion.id));
              const item = row(schema("HyperDeliveryOutcomePage", page));
              assert.equal(item.requirement, policyPrompt(ctx.folder));
              assert.ok(item.verification_summary.includes("policy.md:1"));
              assert.equal(item.reply.session_id, task.session_id);
              assert.equal(finals[0].subject_id, saved.completion.id);
              schema("HyperWorkspaceReportPage", await client.get(taskPath + "/reports"));
            } else {
              assert.ok(!["local_verified", "joint_verified"].includes(claim.state));
              assert.ok(notice.items.some((n) => n.purpose === "blocked"));
            }
            assert.equal(ctx.calls.length, prior);
          });
        },
      );
    },
  );
}

test("a deliberate retry supersedes only the current managed receipt, and archive redacts the links", () =>
  local(inspect, async (client, ctx) => {
    const { path, taskPath, task } = await launch(client, ctx);
    const run = await finished(client, task.run_id);
    assert.equal(run.status, "succeeded");
    const before = (await client.get(path)).completion.id;
    const route = "/turns/" + run.turn_id + "/runs";
    const body = { retry_of_run_id: run.id };
    const accepted = await client.post(route, body, "deliberate");
    const after = await finished(client, accepted.run_id);
    assert.equal(after.status, "succeeded");
    assert.notEqual(after.execution_limit.id, run.execution_limit.id);
    assert.equal(after.execution_limit.work_item_id, task.id);
    const current = await client.get(taskPath);
    assert.equal(current.run_id, after.id);
    assert.equal(current.development_id, task.development_id);
    assert.equal(current.session_id, task.session_id);
    const fresh = (await client.get(path)).completion.id;
    assert.notEqual(fresh, before);
    for (const [id, expected] of [
      [before, run.id],
      [fresh, after.id],
    ]) {
      const item = row(schema("HyperDeliveryOutcomePage", await client.get(outcomes(path, id))));
      assert.equal(item.reply.run_id, expected);
      if (id === before) {
        assert.equal(item.state, "evidence_stale");
        assert.deepEqual(Object.keys(item).sort(), ["id", "reply", "required", "requirement", "state"]);
      } else {
        assert.equal(item.state, "local_verified");
        assert.ok(item.verification_summary);
      }
    }
    assert.deepEqual(await client.post(route, body, "deliberate"), accepted);
    await client.post(route, body, "stale", 409);
    await client.patch("/workspaces/" + task.workspace_id, { archived: true });
    for (const id of [before, fresh]) {
      const item = row(await client.get(outcomes(path, id)));
      assert.equal(item.state, "evidence_stale");
      assert.ok(!item.reply);
    }
    assert.equal(ctx.calls.length, 9);
  }));
