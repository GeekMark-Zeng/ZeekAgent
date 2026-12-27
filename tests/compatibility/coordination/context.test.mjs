import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { withLoopback } from "../../benchmarks/release-model.mjs";
import {
  answer,
  barrier,
  body,
  configure,
  conversations,
  finished,
  inspectPolicy,
  install,
  launch,
  local,
  modelName,
  objective,
  plan,
  planned,
  registerProvider,
  row,
  say,
  scenario,
  schema,
  system,
  wait,
} from "./scenario.mjs";

const input = (client, path, epoch, text) => client.post(path + "/inputs", { database_epoch: epoch, text });
const route = (data) => answer(plan(body(data.messages.at(-1)).message, "Inventory"));
const reply = (text) => answer({ decision: { kind: "reply", text } });

test("local status occupies a message revision without changing the plan or acceptance list", () =>
  local(null, async (client) => {
    const epoch = await configure(client);
    const path = await objective(client, epoch, "Compare both receipts.");
    const before = await client.get(path);
    const incoming = await input(client, path, epoch, "/status");
    assert.equal(incoming.input_revision, 2);
    assert.deepEqual(await client.get(path), before);
    const item = schema("HyperInquiryReceipt", await client.get(path + "/reviews/" + incoming.input_id));
    assert.equal(item.status, "recorded");
    assert.equal(item.snapshot.plan_revision, 1);
    assert.deepEqual((await client.get(path + "/inputs")).items[0].inquiry, item);
    assert.equal((await input(client, path, epoch, "Verify totals.")).input_revision, 3);
    assert.deepEqual(
      (await client.get(path + "/requirements")).items.map((r) => r.input_revision),
      [3, 1],
    );
  }));

test("an unconfigured review stays local and cannot be read by a different objective", () =>
  local(null, async (client) => {
    const epoch = await configure(client);
    const path = await objective(client, epoch, "Review the receipt on disk.");
    const request = await input(client, path, epoch, "/review");
    const suffix = "/reviews/" + request.input_id;
    const review = schema("HyperInquiryReceipt", await client.get(path + suffix));
    assert.equal(review.status, "blocked");
    assert.equal(review.reason, "model_not_configured");
    assert.equal((await client.get(path + "/requirements")).items.length, 1);
    const second = await objective(client, epoch, "Check another receipt.");
    await client.get(second + suffix, { status: 404 });
  }));

test("explicit review uses one advisor call bound to the completed workspace report", () =>
  local(
    (data, _, folder) => {
      if (system(data).includes("available workspace reports")) {
        assert.equal(data.tools.length, 1);
        const [channel] = data.tools;
        assert.equal(channel.type, "function");
        assert.equal(channel.function.name, "HyperReviewAdvice");
        assert.equal(channel.function.parameters.additionalProperties, false);
        return answer({ summary: "Signed.", source_numbers: [1], next_steps: [] });
      }
      return inspectPolicy(data, folder);
    },
    async (client, ctx) => {
      const { path, task, epoch } = await launch(client, ctx);
      assert.equal((await finished(client, task.run_id)).status, "succeeded");
      const completed = await client.get(path);
      const before = ctx.calls.length;
      await input(client, path, epoch, "/status");
      assert.equal(ctx.calls.length, before);
      const review = await input(client, path, epoch, "/review check the stated risks.");
      const item = await wait(
        client,
        path + "/reviews/" + review.input_id,
        (r) => !["queued", "running"].includes(r.status),
      );
      assert.equal(schema("HyperInquiryReceipt", item).status, "answered");
      assert.equal(item.sources[0].run_id, task.run_id);
      assert.equal(item.analysis.summary, "Signed.");
      assert.equal(ctx.calls.length, before + 1);
      assert.deepEqual(await client.get(path), completed);
    },
  ));

test("context clear rotates a live plan once and preserves exact source passages across restart", async () => {
  const first = "Review both inventory snapshots and find conflicts.";
  const pending = barrier();
  await scenario(
    async (data, step) => {
      if (step === 1) await pending.pause();
      return route(data);
    },
    async ({ endpoint, restart, calls }) => {
      let url, passages, parts, current;
      await restart(async (client) => {
        const epoch = await install(client, endpoint);
        const path = await objective(client, epoch, first);
        let before;
        try {
          await pending.start();
          before = await client.get(path);
          url = path + "/context";
          const response = await client.fetch(url);
          const original = row(schema("HyperObjectiveContext", await response.json()));
          assert.equal(original.job_id, before.planning.job_id);
          const key = url + "/" + original.id;
          const sources = schema("HyperContextSources", await client.get(key + "/sources"));
          const source = row(sources);
          const digest = "sha256:" + createHash("sha256").update(JSON.stringify(first)).digest("hex");
          assert.equal(source.digest, digest);
          assert.ok(source.included && source.available);
          assert.ok(!JSON.stringify(sources).includes(first));
          passages = key + "/inputs/" + source.resource_id + "/passages";
          parts = schema("HyperContextInputPassages", await client.get(passages));
          assert.deepEqual(parts.items, [{ text: first, start: 0, end: first.length }]);
          const clear = (id, status) =>
            client.post(url + "/clear", { database_epoch: epoch }, id, status, {
              etag: response.headers.get("etag"),
            });
          const receipt = schema("HyperContextClearReceipt", await clear("clear", 200));
          assert.equal(receipt.context_epoch, 2);
          assert.equal(receipt.restarted_decisions, 1);
          assert.deepEqual(await clear("clear", 200), receipt);
          await clear("again", 412);
        } finally {
          pending.release();
        }
        const after = await planned(client, path);
        assert.equal(after.planning.status, "proposed");
        assert.equal(after.control_epoch, before.control_epoch);
        assert.equal(after.input_revision, 1);
        current = await client.get(url);
        assert.deepEqual(
          current.items.map((r) => r.context_epoch),
          [2, 1],
        );
        assert.deepEqual(await client.get(passages), parts);
        assert.equal(calls.length, 2);
        assert.ok(calls.every((call) => JSON.stringify(call.messages).includes(first)));
      });
      await restart(async (client) => {
        assert.deepEqual(await client.get(url), current);
        assert.deepEqual(await client.get(passages), parts);
      });
    },
  );
});

test("a cleared plan excludes a later local question from new model input", () =>
  local(route, async (client, { calls, endpoint }) => {
    const first = "Prepare the inventory plan.";
    const question = "/review Check the private record from the earlier discussion.";
    const epoch = await install(client, endpoint);
    const path = await objective(client, epoch, first);
    assert.equal((await planned(client, path)).planning.status, "proposed");
    assert.equal((await input(client, path, epoch, question)).input_revision, 2);
    assert.equal((await client.get(path)).input_revision, 1);
    const view = await client.fetch(path + "/context");
    await view.body.cancel();
    await client.post(path + "/context/clear", { database_epoch: epoch }, "clear", 200, {
      etag: view.headers.get("etag"),
    });
    await input(client, path, epoch, "Review the updated inventory.");
    assert.equal((await planned(client, path)).planning.status, "proposed");
    assert.equal(calls.length, 2);
    assert.ok([first, question].every((text) => !JSON.stringify(calls[1]).includes(text)));
    assert.equal((await client.get(path + "/context")).items[0].source_count, 1);
    assert.equal((await client.get(path + "/inputs")).items[1].text, question);
  }));

test("an earlier context receipt is private to its objective", () =>
  local(route, async (client, { endpoint }) => {
    const epoch = await install(client, endpoint);
    const one = await objective(client, epoch, "Inspect the first manifest.");
    await planned(client, one);
    const other = await objective(client, epoch, "Inspect the second manifest.");
    await planned(client, other);
    const receipt = row(await client.get(one + "/context"));
    await client.get(other + "/context/" + receipt.id + "/sources", { status: 404 });
  }));

test("a prior instruction is recorded as the exact visible excerpt with local inquiries excluded", () =>
  local(route, async (client, { endpoint, calls }) => {
    const first = "Inspect the first inventory. " + "Inventory ".repeat(210) + "Private appendix.";
    const question = "/review Compare the confidential ledger entries.";
    const epoch = await install(client, endpoint);
    const path = await objective(client, epoch, first);
    assert.equal((await planned(client, path)).planning.status, "proposed");
    await input(client, path, epoch, question);
    await input(client, path, epoch, "Check the revised inventory.");
    assert.equal((await planned(client, path)).planning.status, "proposed");
    const payload = calls.at(-1);
    const request = body(payload.messages.at(-1));
    assert.deepEqual(request.recent_instructions, [first.slice(0, 2048)]);
    assert.ok(!JSON.stringify(payload).includes("Private appendix"));
    assert.ok(!JSON.stringify(payload).includes(question));
    const receipt = (await client.get(path + "/context")).items[0];
    assert.equal(receipt.source_count, 2);
    const base = path + "/context/" + receipt.id;
    const old = (await client.get(base + "/sources")).items.find((r) => r.version === 1);
    const parts = await client.get(base + "/inputs/" + old.input_id + "/passages");
    assert.deepEqual(
      parts.items.map((part) => part.text),
      request.recent_instructions,
    );
  }));

async function replaceRoute(client, original, endpoint) {
  const definition = { ...original.definition, base_url: endpoint };
  await client.patch("/providers/" + original.id, { definition });
  await configure(client, { coordinator_model_ref: modelName });
}

test("updating a provider endpoint excludes the previous instructions and objective title", () =>
  local(route, async (client, { endpoint }) => {
    const first = "Analyze the private inventory figures for the East region.";
    const later = "Check the totals in the updated report.";
    const selected = await registerProvider(client, endpoint);
    const epoch = await configure(client, { enabled: true, coordinator_model_ref: modelName });
    const path = await objective(client, epoch, first);
    assert.equal((await planned(client, path)).planning.status, "proposed");
    const replacement = {
      count: 0,
      respond(data) {
        assert.ok(!JSON.stringify(data).includes(first) && JSON.stringify(data).includes(later));
        assert.equal(data.tools[0].function.name, "CurrentPlan");
        return route(data);
      },
    };
    await withLoopback(replacement, async (destination) => {
      await replaceRoute(client, selected, destination);
      await input(client, path, epoch, later);
      assert.equal((await planned(client, path)).planning.status, "proposed");
    });
    assert.equal(replacement.count, 1);
    assert.equal((await client.get(path + "/context")).items[0].source_count, 1);
  }));

test("restarted conversation reuses history only on the same route", () =>
  scenario(
    () => reply("Those figures were private."),
    async ({ endpoint, restart, calls }) => {
      const first = "Remember our discussion of the original inventory figures.";
      let selected, epoch, chat;
      await restart(async (client) => {
        selected = await registerProvider(client, endpoint);
        epoch = await configure(client, { enabled: true, coordinator_model_ref: modelName });
        chat = (await say(client, epoch, first)).conversation_id;
      });
      await restart(async (client) => {
        await say(client, epoch, "What did we discuss?", { chat });
        assert.ok(JSON.stringify(calls[1]).includes(first));
        assert.ok(JSON.stringify(calls[1]).includes("Those figures were private."));
        const replacement = {
          count: 0,
          respond(data) {
            assert.ok(!JSON.stringify(data).includes(first));
            assert.ok(!JSON.stringify(data).includes("Those figures were private."));
            return reply("Hello.");
          },
        };
        await withLoopback(replacement, async (destination) => {
          await replaceRoute(client, selected, destination);
          await say(client, epoch, "What can we do today?", { chat });
        });
        assert.equal(replacement.count, 1);
        assert.equal((await client.get(conversations + "/" + chat + "/turns")).items.length, 3);
      });
    },
  ));

test("a conversation without a selected objective cannot read a goal-specific discussion", async () => {
  const first = "Prepare the inventory plan.";
  const question = "Explain the discrepancy for the East region.";
  const response = "Some inventory was returned.";
  await local(
    (data) => (body(data.messages.at(-1)).message === first ? route(data) : reply(response)),
    async (client, { endpoint, calls }) => {
      const epoch = await install(client, endpoint);
      const path = await objective(client, epoch, first);
      const goal = await planned(client, path);
      assert.equal(goal.planning.status, "proposed");
      const { conversation_id } = await say(client, epoch, question, { goal: goal.id });
      await say(client, epoch, "Any other ideas?", { chat: conversation_id });
      assert.ok(!JSON.stringify(calls.at(-1)).includes(question));
      assert.ok(!JSON.stringify(calls.at(-1)).includes(response));
    },
  );
});
