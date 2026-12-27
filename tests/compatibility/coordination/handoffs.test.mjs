import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync } from "node:fs";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { runtime } from "../../../evals/runners/runtime.mjs";
import { environment, withService } from "../../benchmarks/native-service.mjs";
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
  outcomes,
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

function exchange({ mode = "standard", partial = false, control, offline }, run) {
  const interrupt = control && barrier();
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
        if (control === "pause" && current.next_offset !== null) await interrupt.pause();
        if (control === "revoke" && current.next_offset === null) {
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
          const action = async (name) => update(client, path + "/" + name, epoch, (await client.get(path)).version, {});
          try {
            await interrupt.start();
            receiver = await client.get(sink);
            count = ctx.calls.length;
            if (control === "pause") await action("pause");
            else await revoke(client, path, epoch, await rule(client, path));
          } finally {
            interrupt.release();
          }
          const ran = await finished(client, receiver.run_id);
          if (control === "pause") {
            assert.equal(ran.status, "succeeded", ran.reason);
            assert.equal(row(await client.get(sink + "/dependencies")).state, "read");
            assert.equal(captured.map((r) => r.text).join(""), note);
            assert.equal((await client.get(path)).closure, "open");
            const before = ctx.calls.length;
            await action("resume");
            assert.equal((await client.get(path)).closure, "completed");
            assert.equal(ctx.calls.length, before);
            return;
          }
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
        if (!offline) await writeFile(join(work.producer, "release.md"), "Intervening edit");
        const descriptor = "/handoffs/" + edge.handoff.id + "/source?objective_id=" + goal.id;
        state.target = sink + descriptor;
        state.receiver = second;
        state.publisher = first;
        state.meta = schema("HyperHandoffFileSource", await client.get(state.target));
        assert.equal(state.meta.run_id, first.run_id);
        assert.equal(state.meta.digest, edge.handoff.digest);
        await client.get(source + descriptor, { status: 404 });
        assert.deepEqual((await client.get(sink + "/joint-attempts")).items, []);
      });
      if (offline) await offline(ctx, state);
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
    exchange({ mode, partial }, async (client, { target, meta, path, epoch, sink }) => {
      assert.deepEqual(await client.get(target), meta);
      await revoke(client, path, epoch, await rule(client, path));
      await client.get(target, { status: 404 });
      assert.equal((await client.get(path)).closure, "open");
      assert.ok(!row(await client.get(sink + "/dependencies")).handoff);
    }),
  );
}

test("revocation during an in-flight read fences the late model action", () => exchange({ control: "revoke" }));

test("pausing coordination preserves an issued read and delays publication until resume", () =>
  exchange({ control: "pause" }));

async function checkPartialBackup({ root, profile, calls }, { path, sink, target, receiver, publisher, epoch, meta }) {
  const before = calls.length;
  const sealed = join(root, "backup");
  const restored = join(root, "restored");
  // Never ask the system credential store for a backup key.
  const key = "ZEEK_BACKUP_HANDOFF_TEST";
  const env = {
    ...environment(),
    ZEEK_USER_HOME: join(root, "home"),
    [key]: randomBytes(32).toString("base64url") + "=",
  };
  function migrate(action, ...args) {
    const result = spawnSync(join(runtime, "zeekagent-migrate.exe"), [action, ...args], {
      cwd: root,
      env,
      encoding: "utf8",
      timeout: 30_000,
      windowsHide: true,
    });
    if (result.error) throw result.error;
    assert.equal(result.status, 0, "Offline test " + action + " failed: " + result.stderr);
    return JSON.parse(result.stdout);
  }
  const backup = migrate("backup", "--source", profile, "--target", sealed, "--key-env", key);
  const recovery = migrate(
    "restore",
    "--backup",
    sealed,
    "--backup-sha256",
    backup.backup_sha256,
    "--target",
    restored,
    "--key-env",
    key,
  );
  assert.equal(recovery.review.blockers.length, 0);
  migrate("activate", "--target", restored, "--review-sha256", recovery.review_sha256);
  delete env[key];
  await withService(restored, async (client) => {
    const goal = await client.get(path);
    assert.ok(goal.review_required && goal.closure === "open");
    const paused = await client.get(path + "/progress");
    assert.ok(paused.review_required && !paused.highlights?.length);
    await client.get(target, { status: 404 });
    const review = path + "/restore-review";
    const first = schema("HyperRestoreReview", await client.get(review + "?limit=1"));
    assert.notEqual(first.database_epoch, epoch);
    assert.equal(first.task_count, 2);
    assert.equal(first.comparison, "original_unavailable");
    assert.equal(first.eligibility, "execution_recorded");
    assert.ok(first.next_cursor);
    const next = schema(
      "HyperRestoreReview",
      await client.get(review + "?cursor=" + encodeURIComponent(first.next_cursor)),
    );
    const items = [...first.items, ...next.items];
    assert.deepEqual(new Set(items.map((t) => t.task_id)), new Set([publisher.id, receiver.id]));
    assert.ok(items.every((t) => t.last_known === null));
    const files = schema("HyperRestoreFilePage", await client.get(review + "/tasks/" + publisher.id + "/files"));
    assert.deepEqual(
      files.items.map((f) => [f.path, f.backup.digest]),
      [["release.md", meta.digest]],
    );
    assert.equal((await client.get(sink)).run_id, receiver.run_id);
    assert.equal((await rule(client, path)).status, "review_required");
    await update(client, path + "/resume", first.database_epoch, goal.version, {}, { status: 409 });
  });
  assert.equal(calls.length, before);
}

test("offline restore retains a partial handoff as history without importing its authority", () =>
  exchange({ partial: true, offline: checkPartialBackup }));

// The relay knows the same text even in the partial case. Matching bytes in
// another workspace must not confer the missing upstream read authority.
function relay(partial) {
  const titles = ["Originate certificate", "Relay certificate", "Consume certificate", "Unrelated certificate"];
  let lines, proposal;
  return local(
    (data) => {
      if (planning(data)) return answer(proposal);
      const keep = scope(data);
      if (keep) return keep;
      if (reviewing(data)) return tool("report_missing_evidence", { reason: "No signed release was available." });
      const text = JSON.stringify(data.messages);
      const actor = row({ items: titles.map((_, i) => i).filter((i) => text.includes(titles[i])) });
      const seen = observations(data);
      let step = seen.length;
      const connected = actor === 1 || actor === 2;
      assert.equal(names(data).has("read_handoff"), connected);
      if (connected) {
        if (step === 0) return tool("list_handoffs", {});
        const short = partial && actor === 1;
        if (step === 1) return tool("read_handoff", { handoff_id: row(seen[0]).id, length: short ? 8 : 80 });
        assert.equal(seen[1].text, short ? note.slice(0, 8) : note);
        assert.equal(seen[1].next_offset === null, !short);
        step -= 2;
      }
      if (actor < 2) {
        if (step === 0) return tool("write_file", { path: "release.md", content: note });
        step--;
      }
      if (step === 0) return tool("read_file", { path: "release.md" });
      if (step === 1) return assurance([lines[actor]], "release.md", actor < 2);
      return answer("The signed release was checked.");
    },
    async (client, { root, endpoint, calls }) => {
      const folders = ["Source", "Relay", "Sink", "Control"].map((name) => join(root, name));
      const ids = [];
      for (const folder of folders) {
        await mkdir(folder);
        ids.push((await register(client, folder)).id);
      }
      lines = [
        'Write a signed release in "' + folders[0] + '" to release.md.',
        'Read the granted release and write a signed release in "' + folders[1] + '" to release.md.',
        'Read the granted relay and check release.md in "' + folders[2] + '".',
        'Check the signed release.md in "' + folders[3] + '".',
      ];
      for (const folder of folders.slice(2)) await writeFile(join(folder, "release.md"), note);
      const file_handoffs = [0, 1].map((i) => ({
        producer_workspace_id: ids[i],
        recipient_workspace_id: ids[i + 1],
        path: "release.md",
        required_result: "Certificate " + i,
      }));
      proposal = {
        summary: "Check a relay and an independent control",
        proposals: titles.map((outcome, i) => ({ outcome, workspace_reference: folders[i] })),
        dependencies: file_handoffs.map(({ required_result }, i) => ({
          upstream_index: i,
          downstream_index: i + 1,
          required_result,
        })),
        source_assignments: lines.map((quote, i) => ({ quote, owner_index: i, participant_indices: [i] })),
      };
      const epoch = await install(client, endpoint, true);
      const path = await objective(client, epoch, lines.join("\n"), {
        file_handoffs,
        execution_settings: {
          model_ref: modelName,
          harness_mode: "standard",
          verification_strategy: "standard",
          permission_level: "workspace_full",
        },
      });
      const plan = await planned(client, path);
      assert.equal(plan.planning.status, "proposed", plan.planning.reason);
      const page = await wait(client, tasks + "?objective_id=" + plan.id, (p) => p.items.length === 4);
      const urls = ids.map(
        (id) => tasks + "/" + row({ items: page.items.filter((task) => task.workspace_id === id) }).id,
      );
      for (const i of partial ? [0, 1, 3] : [0, 1, 2, 3]) {
        const task = await wait(client, urls[i], (task) => task.run_id);
        const run = await finished(client, task.run_id);
        assert.equal(run.status, "succeeded", run.reason);
      }
      const delivery = await client.get(path);
      const edge = async () => row(await client.get(urls[2] + "/dependencies"));
      if (partial) {
        assert.equal(delivery.closure, "open");
        assert.ok(!(await edge()).handoff);
        assert.ok(!(await client.get(urls[2])).run_id);
        return;
      }
      assert.equal(delivery.closure, "completed");
      assert.equal((await edge()).state, "read");
      const before = calls.length;
      const upstream = row(await client.get(path + "/inputs")).file_handoffs[0];
      await revoke(client, path, epoch, upstream);
      assert.equal((await client.get(path)).closure, "open");
      const changed = schema("HyperDeliveryOutcomePage", await client.get(outcomes(path, delivery.completion.id)));
      const valid = changed.items.filter((item) => item.state === "local_verified").map((item) => item.requirement);
      assert.deepEqual(new Set(valid), new Set([lines[0], lines[3]]));
      assert.ok(!(await edge()).handoff);
      assert.equal(calls.length, before);
    },
  );
}

test("a partial upstream read never grants the matching relay file to its consumer", () => relay(true));
test("withdrawing a published input invalidates its dependents and preserves unrelated work", () => relay(false));
