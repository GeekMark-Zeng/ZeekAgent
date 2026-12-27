import test from "node:test";
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import {
  answer,
  assurance,
  barrier,
  configure,
  finished,
  install,
  local,
  modelName,
  names,
  note,
  objective,
  objectives,
  observations,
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

const purpose = "Signed release note";
async function pair(client, root) {
  const producer = join(root, "Producer"),
    recipient = join(root, "Recipient");
  await mkdir(producer);
  await mkdir(recipient);
  return {
    producer,
    recipient,
    rule: {
      producer_workspace_id: (await register(client, producer)).id,
      recipient_workspace_id: (await register(client, recipient)).id,
      path: "release.md",
      required_result: purpose,
    },
  };
}

async function rule(client, path) {
  const input = row(schema("HyperInputPage", await client.get(path + "/inputs")));
  assert.equal(input.file_handoffs.length, 1);
  return input.file_handoffs[0];
}

function revoke(client, path, epoch, item, status = 200) {
  return update(client, path + "/file-handoffs/" + item.id + "/withdraw", epoch, item.version, {}, { status });
}

test("file designations require the original version and remain withdrawn on restart", () =>
  scenario(null, async ({ restart, root }) => {
    let path, revoked;
    await restart(async (client) => {
      const epoch = await configure(client);
      const work = await pair(client, root);
      path = await objective(client, epoch, "Work on a signed note.", { file_handoffs: [work.rule] });
      const original = await rule(client, path);
      assert.equal(original.status, "active");
      revoked = schema("HyperFileHandoffState", await revoke(client, path, epoch, original));
      assert.equal(revoked.status, "revoked");
      await revoke(client, path, epoch, original, 412);
    });
    await restart(async (client) => assert.deepEqual(await rule(client, path), revoked));
  }));

test("unsafe handoffs are rejected before work or model contact", () =>
  local(null, async (client, { root, calls }) => {
    const epoch = await configure(client);
    const work = await pair(client, root);
    for (const path of ["../unsafe", ".env.local", ".git/config", ".zeek/key", "notes/*", "secret.pem"]) {
      const body = { database_epoch: epoch, text: "Read release notes.", file_handoffs: [{ ...work.rule, path }] };
      await client.post(objectives, body, undefined, 422);
    }
    assert.deepEqual((await client.get(objectives)).items, []);
    assert.deepEqual((await client.get(tasks)).items, []);
    assert.equal(calls.length, 0);
  }));

function exchange(mode, partial, interrupt, run) {
  let work, write, consume;
  const captured = [];
  return scenario(
    async (data) => {
      if (planning(data)) {
        return answer({
          summary: "Exchange the signed release.",
          proposals: [
            { outcome: "Create signed release", workspace_reference: work.producer },
            { outcome: "Compare signed release", workspace_reference: work.recipient },
          ],
          dependencies: [{ upstream_index: 0, downstream_index: 1, required_result: purpose }],
          source_assignments: [write, consume].map((quote, i) => ({
            quote,
            owner_index: i,
            participant_indices: [i],
          })),
        });
      }
      const keep = scope(data);
      if (keep) return keep;
      if (reviewing(data)) return tool("report_missing_evidence", { reason: "The document was not available." });
      const results = observations(data);
      const tools = names(data);
      if (JSON.stringify(data.messages).includes("Create signed release")) {
        assert.ok(!tools.has("list_handoffs") && !tools.has("read_handoff"));
        if (!results.length) return tool("write_file", { path: "release.md", content: note });
        if (results.length === 1) return tool("read_file", { path: "release.md" });
        if (results.length === 2) return assurance([write], "release.md", true);
        return answer("Signed release note written.");
      }
      assert.ok(tools.has("read_handoff") && tools.has("list_handoffs"));
      if (!results.length) return tool("list_handoffs", {});
      const grant = row(results[0]).id;
      if (results.length === 1) return tool("read_handoff", { handoff_id: grant, length: 8 });
      const current = results.at(-1);
      if (current.receipt_id) {
        captured.push(current);
        if (interrupt && current.next_offset === null) {
          await interrupt.pause();
          return tool("write_file", { path: "late.md", content: note });
        }
      }
      if (results.length === 2 && !partial)
        return tool("read_handoff", { handoff_id: grant, offset: current.next_offset });
      if (results.length === 3 - Number(partial)) return tool("read_file", { path: "local.md" });
      if (results.length === 4 - Number(partial)) return assurance([consume], "local.md");
      return answer("Compared the signed release.");
    },
    async (ctx) => {
      let state;
      await ctx.restart(async (client) => {
        work = await pair(client, ctx.root);
        write = 'Write release.md in "' + work.producer + '" containing the signed release note.';
        consume = 'Check the signed release note against local.md in "' + work.recipient + '".';
        const epoch = await install(client, ctx.endpoint, true);
        await writeFile(join(work.recipient, "local.md"), note);
        const path = await objective(client, epoch, write + "\n" + consume, {
          file_handoffs: [work.rule],
          execution_settings: {
            model_ref: modelName,
            harness_mode: mode,
            verification_strategy: "standard",
            permission_level: "workspace_full",
          },
        });
        const goal = await planned(client, path);
        assert.equal(goal.planning.status, "proposed");
        const { items } = await wait(client, tasks + "?objective_id=" + goal.id, (page) => page.items.length === 2);
        const find = (id) => tasks + "/" + items.find((task) => task.workspace_id === id).id;
        const source = find(work.rule.producer_workspace_id),
          sink = find(work.rule.recipient_workspace_id);
        state = { path, goal, epoch, source, sink };
        if (interrupt) {
          let receiver, count;
          try {
            await interrupt.start();
            receiver = await client.get(sink);
            count = ctx.calls.length;
            await revoke(client, path, epoch, await rule(client, path));
          } finally {
            interrupt.release();
          }
          const ran = await finished(client, receiver.run_id);
          assert.ok(["failed", "cancelled"].includes(ran.status));
          assert.ok(!existsSync(join(work.recipient, "late.md")));
          assert.equal((await client.get(path)).closure, "open");
          assert.equal(ctx.calls.length, count);
          return;
        }
        const first = await wait(client, source, (r) => r.run_id);
        const sent = await finished(client, first.run_id);
        assert.equal(sent.harness_mode, "standard");
        assert.equal(sent.status, "succeeded");
        const edge = row(schema("HyperPrerequisitePage", await client.get(sink + "/dependencies")));
        assert.ok(edge.handoff);
        const second = await wait(client, sink, (r) => r.run_id);
        const ran = await finished(client, second.run_id);
        assert.equal(ran.harness_mode, "standard");
        assert.equal(ran.status, "succeeded");
        const after = row(await client.get(sink + "/dependencies"));
        assert.equal(after.state, partial ? "available" : "read");
        assert.equal((await client.get(path)).closure, partial ? "open" : "completed");
        assert.equal(captured.map((r) => r.text).join(""), partial ? note.slice(0, 8) : note);
        assert.equal(new Set(captured.map((r) => r.receipt_id)).size, 1);
        await writeFile(join(work.producer, "release.md"), "Intervening edit");
        const descriptor = "/handoffs/" + edge.handoff.id + "/source?objective_id=" + goal.id;
        state.target = sink + descriptor;
        state.meta = schema("HyperHandoffFileSource", await client.get(state.target));
        assert.equal(state.meta.run_id, first.run_id);
        assert.equal(state.meta.digest, edge.handoff.digest);
        await client.get(source + descriptor, { status: 404 });
        assert.deepEqual((await client.get(sink + "/joint-attempts")).items, []);
      });
      if (run) await ctx.restart((client) => run(client, state));
    },
  );
}

for (const [mode, partial] of [
  ["standard", false],
  ["standard", true],
  ["sim", false],
]) {
  test("only complete immutable reads can close " + mode + (partial ? " partial handoffs" : " handoffs"), () =>
    exchange(mode, partial, null, async (client, { target, meta, path, epoch, sink }) => {
      assert.deepEqual(await client.get(target), meta);
      await revoke(client, path, epoch, await rule(client, path));
      await client.get(target, { status: 404 });
      assert.equal((await client.get(path)).closure, "open");
      assert.ok(!row(await client.get(sink + "/dependencies")).handoff);
    }),
  );
}

test("revocation during an in-flight read fences the late model action", () =>
  exchange("standard", false, barrier()));
