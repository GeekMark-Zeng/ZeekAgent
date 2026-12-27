import assert from "node:assert/strict";
import test from "node:test";
import {
  answer,
  barrier,
  configure,
  conversations,
  hyper,
  install,
  local,
  modelName,
  objective,
  objectives,
  plan,
  register,
  registerProvider,
  row,
  scenario,
  schema,
  update,
  wait,
} from "./scenario.mjs";

test("a new profile never opts into coordination implicitly", () =>
  scenario(null, async ({ restart }) => {
    let epoch;
    await restart(async (client) => {
      const state = schema("HyperState", await client.get(hyper));
      assert.equal(state.enabled, false);
      assert.equal(state.dispatch_enabled, false);
      assert.equal(state.effective_model_ref, null);
      assert.equal(state.model_reason, "model_not_configured");
      const rejected = await client.post(
        objectives,
        { database_epoch: state.database_epoch, text: "Review." },
        "cold",
        409,
      );
      assert.equal(rejected.error.details.reason, "coordination_disabled");
      epoch = await configure(client);
    });
    await restart(async (client) => {
      const state = await client.get(hyper);
      assert.equal(state.database_epoch, epoch);
      assert.ok(state.enabled && !state.dispatch_enabled);
      assert.deepEqual((await client.get(objectives)).items, []);
    });
  }));

test("without a model the source passage retains its exact offsets and remains unassigned", () =>
  local(null, async (client) => {
    const epoch = await configure(client);
    const text = "  Compare both workspaces and verify the shared result.\n";
    const path = await objective(client, epoch, text, {}, "same");
    assert.equal(await objective(client, epoch, text, {}, "same"), path);
    const state = schema("HyperObjectiveDetail", await client.get(path));
    assert.equal(state.work_item_count, 0);
    assert.equal(state.unassigned_required, 1);
    assert.equal(row(schema("HyperInputPage", await client.get(path + "/inputs"))).text, text);
    const check = row(await client.get(path + "/requirements"));
    assert.equal(check.state, "unassigned");
    assert.equal(check.text, text.trim());
    assert.equal(text.slice(check.start, check.end), check.text);
    const old = await client.post(objectives, { database_epoch: "wrong", text }, "same", 409);
    assert.equal(old.error.details.reason, "database_epoch_changed");
  }));

test("pause holds follow-ups, stale resumes fail and stop cancels the held inputs", () =>
  local(null, async (client) => {
    const epoch = await configure(client);
    const path = await objective(client, epoch, "Retain the plan");
    const pause = () => update(client, path + "/pause", epoch, 1, {}, { id: "hold" });
    const paused = await pause();
    assert.equal(paused.control_epoch, 2);
    assert.deepEqual(await pause(), paused);
    await update(client, path + "/resume", epoch, 1, {}, { status: 412 });
    const extra = await client.post(path + "/inputs", { database_epoch: epoch, text: "Check the figures." });
    const states = async () => (await client.get(path + "/inputs")).items.map((r) => r.delivery_state);
    assert.deepEqual(await states(), ["held", "held"]);
    const resumed = await update(client, path + "/resume", epoch, extra.version, {});
    assert.equal(resumed.intent, "active");
    assert.equal(resumed.control_epoch, 3);
    const stopped = await update(client, path + "/stop", epoch, resumed.version, {});
    assert.equal(stopped.intent, "stopped");
    assert.equal(stopped.control_epoch, 4);
    assert.deepEqual(await states(), ["cancelled", "cancelled"]);
  }));

test("restart keeps the ordered snapshot and a single conversation", () =>
  scenario(null, async ({ restart }) => {
    let path, first;
    await restart(async (client) => {
      const epoch = await configure(client);
      path = await objective(client, epoch, "Inspect documentation.");
      for (const text of ["Also review attachments.", "Check the summary."]) {
        await client.post(path + "/inputs", { database_epoch: epoch, text });
      }
      first = await client.get(path + "/inputs?limit=2");
    });
    await restart(async (client) => {
      const last = await client.get(path + "/inputs?cursor=" + encodeURIComponent(first.next_cursor));
      assert.deepEqual(
        [...first.items, ...last.items].map((r) => r.input_revision),
        [3, 2, 1],
      );
      const page = schema("HyperConversationPage", await client.get(conversations + "?include_activity=true"));
      assert.equal(row(page).objective_count, 1);
    });
  }));

test("disabling a provider keeps the explicit selection without using it", () =>
  local(null, async (client, { endpoint }) => {
    const selected = await registerProvider(client, endpoint);
    await configure(client, { enabled: true, coordinator_model_ref: modelName });
    await client.patch("/providers/" + selected.id, { enabled: false });
    const status = await client.get(hyper);
    assert.equal(status.coordinator_model_ref, modelName);
    assert.equal(status.effective_model_ref, null);
    assert.equal(status.model_status, "unavailable");
    assert.ok(status.model_reason);
  }));

test("replacing a provider under its old name never sends a new turn until reselection", () =>
  scenario(
    () => answer("Unexpected call"),
    async ({ restart, endpoint, calls }) => {
      let epoch;
      await restart(async (client) => {
        const first = await registerProvider(client, "http://127.0.0.1:47842/v1");
        epoch = await configure(client, { enabled: true, coordinator_model_ref: modelName });
        const removed = await client.fetch("/providers/" + first.id, {
          method: "DELETE",
          status: [200, 204],
          id: "remove",
          etag: '"' + first.version + '"',
        });
        await removed.body?.cancel();
        const second = await registerProvider(client, endpoint);
        assert.notEqual(first.id, second.id);
      });
      await restart(async (client) => {
        const state = await client.get(hyper);
        assert.equal(state.effective_model_ref, null);
        assert.equal(state.model_reason, "coordinator_binding_changed");
        await configure(client);
        assert.equal((await client.get(hyper)).model_status, "unavailable");
        const reply = await client.post(
          objectives + "?new_conversation=true",
          {
            database_epoch: epoch,
            interpretation: "conversation",
            text: "Summarize the current plan.",
          },
          "message",
          503,
        );
        assert.equal(reply.error.details.reason, "coordinator_binding_changed");
        await configure(client, { coordinator_model_ref: modelName });
        assert.equal((await client.get(hyper)).effective_model_ref, modelName);
        assert.equal(calls.length, 0);
      });
    },
  ));

for (const action of ["resume", "restart", "disconnect"]) {
  test("pending planning keeps its activation boundary on " + action, async () => {
    const pending = barrier();
    const prompt = (folder) => 'Read policy.md in "' + folder + '" and identify the required manifest.';
    await scenario(
      async (_, step, folder) => {
        if (step === 1) await pending.pause();
        if (action === "disconnect") return null;
        return answer({ ...plan(prompt(folder), folder), summary: step === 1 ? "Before pause" : "After resume" });
      },
      async ({ restart, endpoint, folder, calls }) => {
        let path, job;
        const check = async (client) => {
          const result = await wait(client, job, (item) =>
            ["succeeded", "failed", "recovery_required"].includes(item.status),
          );
          const state = await client.get(path);
          if (action === "disconnect") {
            assert.equal(result.status, "recovery_required");
            assert.equal(state.work_item_count, 0);
            assert.equal(calls.length, 1);
          } else {
            assert.equal(result.status, "succeeded");
            assert.equal(state.planning.plan.summary, "After resume");
            assert.equal(state.planning.job_id, result.id);
            assert.equal(state.work_item_count, 1);
            assert.equal(result.result.usage.total_tokens, 50);
            assert.equal((await client.get(path + "/context")).items.length, 1);
            assert.equal(calls.length, 2);
          }
        };
        await restart(async (client) => {
          try {
            const epoch = await install(client, endpoint);
            await register(client, folder);
            path = await objective(client, epoch, prompt(folder));
            await pending.start();
            job = "/jobs/" + (await client.get(path)).planning.job_id;
            await configure(client, { enabled: false });
            if (action !== "restart") await configure(client);
          } finally {
            pending.release();
          }
          if (action === "restart") {
            const item = await wait(client, job, (state) => state.status !== "running");
            assert.equal(item.status, "queued");
            assert.equal((await client.get(path)).work_item_count, 0);
          } else await check(client);
        });
        if (action === "restart")
          await restart(async (client) => {
            assert.equal((await client.get(job)).status, "queued");
            assert.equal((await client.get(path)).work_item_count, 0);
            await configure(client);
            await check(client);
          });
      },
    );
  });
}
