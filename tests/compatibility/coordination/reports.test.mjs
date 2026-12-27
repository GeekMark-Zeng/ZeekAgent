import assert from "node:assert/strict";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import {
  answer,
  assurance,
  barrier,
  finished,
  install,
  local,
  modelName,
  note,
  objective,
  observations,
  outcomes,
  plan,
  planned,
  planning,
  register,
  reviewing,
  row,
  scenario,
  scope,
  system,
  tasks,
  tool,
  update,
  updates,
  wait,
} from "./scenario.mjs";

function proposal(paths, lines) {
  return {
    summary: "Review signed releases",
    proposals: Object.entries(paths).map(([name, workspace_reference]) => ({
      outcome: "Check release " + name,
      workspace_reference,
    })),
    dependencies: [],
    source_assignments: Object.values(lines).map((quote, owner_index) => ({
      quote,
      owner_index,
      participant_indices: [owner_index],
    })),
  };
}

async function begin(client, endpoint, folders, text, paused) {
  const epoch = await install(client, endpoint, true);
  const registered = new Map();
  for (const [name, path] of Object.entries(folders)) {
    await mkdir(path);
    await writeFile(join(path, "release.md"), note);
    const workspace = await register(client, path);
    registered.set(workspace.id, name);
    if (name === paused)
      await client.patch("/workspaces/" + workspace.id + "/hyperagent-policy", {
        database_epoch: epoch,
        intake: "paused",
      });
  }
  const path = await objective(client, epoch, text, {
    execution_settings: {
      permission_level: "workspace_full",
      model_ref: modelName,
      harness_mode: "standard",
      verification_strategy: "standard",
    },
  });
  const goal = await planned(client, path);
  assert.equal(goal.planning.status, "proposed");
  const page = await wait(client, tasks + "?objective_id=" + goal.id, (r) => r.items.length === registered.size);
  const urls = Object.fromEntries(page.items.map((r) => [registered.get(r.workspace_id), tasks + "/" + r.id]));
  return { epoch, path, goal: goal.id, urls };
}

test("an actual checked file emits one milestone before delivery without a progress inference", async () => {
  const pending = barrier();
  let folders, lines;
  await local(
    async (data) => {
      if (planning(data)) return answer(proposal(folders, lines));
      if (scope(data)) return scope(data);
      const results = observations(data);
      if (!results.length) return tool("write_file", { path: "note.md", content: note });
      if (results.length === 1) return tool("read_file", { path: "note.md" });
      if (results.length === 2) return assurance([lines.Writer], "note.md", true);
      await pending.pause();
      return answer("Signed note delivered.");
    },
    async (client, { root, endpoint, calls }) => {
      folders = { Writer: join(root, "Writer") };
      lines = { Writer: 'In "' + folders.Writer + '" write note.md containing the signed release.' };
      const { goal, path, urls } = await begin(client, endpoint, folders, lines.Writer);
      let task, interim;
      try {
        await pending.start();
        task = await client.get(urls.Writer);
        interim = await updates(client, goal, "milestone");
        assert.deepEqual(await updates(client, goal, "execution_summary"), []);
        assert.deepEqual(await updates(client, goal, "final"), []);
      } finally {
        pending.release();
      }
      assert.equal((await finished(client, task.run_id)).status, "succeeded");
      assert.equal((await client.get(path)).closure, "completed");
      assert.equal(interim.length, 1);
      const { source } = interim[0];
      assert.equal(source.milestone, "checking");
      assert.equal(source.count, 1);
      assert.equal(source.task_id, task.id);
      assert.ok(!JSON.stringify(source).includes("note.md"));
      assert.deepEqual(await updates(client, goal, "milestone"), interim);
      assert.deepEqual(await updates(client, goal, "milestone", false), []);
      assert.equal((await updates(client, goal, "execution_summary")).length, 1);
      assert.equal((await updates(client, goal, "final")).length, 1);
      assert.equal(calls.length, 6);
    },
  );
});

test("a lost model response after a workspace update remains a single unresolved request across restart", async () => {
  let folders, lines;
  const progress = "I saved the signed release note.";
  const steps = [];
  await scenario(
    (data) => {
      if (planning(data)) return answer(proposal(folders, lines));
      if (scope(data)) return scope(data);
      const count = observations(data).length;
      steps.push(count);
      if (!count) return tool("write_file", { path: "note.md", content: note });
      if (count === 1) return tool("report_to_coordinator", { kind: "progress", summary: progress });
      return null;
    },
    async ({ root, endpoint, restart }) => {
      folders = { Writer: join(root, "Writer") };
      lines = { Writer: 'In "' + folders.Writer + '" write note.md containing the signed release.' };
      const observe = async (client, goal, task) => {
        const run = await finished(client, task.run_id);
        assert.equal(run.status, "recovery_required");
        const stage = row({ items: await updates(client, goal, "stage") });
        assert.equal(stage.source.label, progress);
        const block = row({ items: await updates(client, goal, "blocked") });
        assert.equal(block.state, "pending");
        assert.equal(block.source.session_id, task.session_id);
        assert.equal(block.source.task_id, task.id);
        assert.equal(block.source.id, task.run_id);
        assert.equal(block.source.label, "The connection was interrupted. Check the model request before continuing.");
        assert.deepEqual(await updates(client, goal, "final"), []);
        assert.deepEqual(steps, [0, 1, 2]);
        return [stage.id, block.id];
      };
      const { goal, task, notifications } = await restart(async (client) => {
        const { goal, urls } = await begin(client, endpoint, folders, lines.Writer);
        const task = await wait(client, urls.Writer, (item) => item.run_id);
        return { goal, task, notifications: await observe(client, goal, task) };
      });
      await restart(async (client) => assert.deepEqual(await observe(client, goal, task), notifications));
    },
  );
});

test("an interim workspace report cannot change verification ownership", async () => {
  const steps = [];
  let original;
  await local(
    (data, _, folder) => {
      if (planning(data)) return answer(plan(original, folder, "Inspect release batch 01"));
      if (scope(data)) {
        steps.push("scope");
        return scope(data);
      }
      assert.equal(reviewing(data), false);
      const count = observations(data).length;
      steps.push(["read", "submit", "report", "answer"][count]);
      if (!count) return tool("read_file", { path: "release.txt" });
      if (count === 1) {
        assert.equal(observations(data)[0].text, "Release 01 accepted.");
        const refs = { dependency_paths: ["release.txt"], process_ids: [], status: "passed" };
        return tool("submit_verification", {
          ...refs,
          summary: "Observed check result.",
          findings: [],
          affected_paths: [],
          acceptance_items: [
            {
              ...refs,
              requirement: original,
              evidence_kind: "inspection",
              evidence: "Inspected the changed content and the supporting source.",
            },
          ],
        });
      }
      if (count === 2) return tool("report_to_coordinator", { kind: "result", summary: "Release 01 accepted." });
      return answer("The release was accepted.");
    },
    async (client, { calls, folder, endpoint }) => {
      await writeFile(join(folder, "release.txt"), "Release 01 accepted.");
      original = 'Inspect the release note in "' + folder + '".';
      const epoch = await install(client, endpoint, true);
      await register(client, folder);
      const path = await objective(client, epoch, original, {
        execution_settings: { model_ref: modelName, harness_mode: "standard", verification_strategy: "standard" },
      });
      const goal = await planned(client, path);
      const item = row(
        await wait(client, tasks + "?objective_id=" + goal.id, (r) => r.items[0]?.state === "dispatched"),
      );
      const detail = tasks + "/" + item.id;
      assert.equal((await finished(client, (await client.get(detail)).run_id)).status, "succeeded");
      assert.equal((await client.get(path)).closure, "completed");
      assert.deepEqual(steps, ["scope", "read", "submit", "report", "answer"]);
      assert.equal(calls.length, 6);
      assert.ok(JSON.stringify(calls[2].messages).includes("Inspect release batch 01"));
      const reports = (await client.get(detail + "/reports")).items;
      assert.deepEqual(
        reports.filter((r) => r.kind === "result").map((r) => r.summary),
        ["Release 01 accepted."],
      );
      const claim = row(await client.get(path + "/requirements"));
      assert.equal(claim.state, "local_verified");
      assert.equal(claim.text, original);
    },
  );
});

test("a settled rollup distinguishes completed, request failures and incomplete work", async () => {
  let folders, lines;
  await local(
    (data) => {
      if (planning(data)) return answer(proposal(folders, lines));
      if (scope(data)) return scope(data);
      if (JSON.stringify(data.messages).includes("Check release Quality")) return { rejectRequest: true };
      const results = observations(data);
      if (!results.length) return tool("read_file", { path: "release.md" });
      if (results.length === 1) return assurance([lines.Shipping], "release.md");
      return answer("Checked the signed release.");
    },
    async (client, { root, endpoint, calls }) => {
      const labels = ["Shipping", "Quality", "Deferred"];
      folders = Object.fromEntries(labels.map((name) => [name, join(root, name)]));
      lines = Object.fromEntries(labels.map((name) => [name, 'In "' + folders[name] + '", inspect release.md.']));
      const { epoch, path, goal, urls } = await begin(
        client,
        endpoint,
        folders,
        Object.values(lines).join("\n"),
        "Deferred",
      );
      for (const [name, status] of [
        ["Shipping", "succeeded"],
        ["Quality", "failed"],
      ]) {
        const active = await wait(client, urls[name], (r) => r.run_id);
        assert.equal((await finished(client, active.run_id)).status, status);
      }
      assert.deepEqual(await updates(client, goal, "execution_summary"), []);
      const waiting = await client.get(urls.Deferred);
      assert.ok(!waiting.run_id);
      const prior = calls.length;
      await update(client, urls.Deferred + "/stop", epoch, waiting.version, { objective_id: goal });
      const summary = await updates(client, goal, "execution_summary");
      assert.equal(summary.length, 1);
      const [entry] = summary;
      assert.equal(entry.state, "recorded");
      assert.equal(entry.source_count, 3);
      const results = entry.execution_summary;
      assert.deepEqual(
        results.map((r) => [r.workspace_name, r.status]),
        [
          ["Shipping", "completed"],
          ["Quality", "failed"],
          ["Deferred", "incomplete"],
        ],
      );
      assert.equal(results[0].verification_status, "completed");
      assert.equal(results[2].session_id, null);
      assert.deepEqual(await updates(client, goal, "execution_summary", false), []);
      assert.deepEqual(await updates(client, goal, "final"), []);
      assert.equal((await client.get(path)).closure, "open");
      assert.deepEqual(await updates(client, goal, "execution_summary"), summary);
      await client.patch("/workspaces/" + results[0].workspace_id, { archived: true });
      const [redacted] = await updates(client, goal, "execution_summary");
      assert.equal(redacted.id, entry.id);
      assert.equal(redacted.execution_summary[0].session_id, null);
      assert.equal(calls.length, prior);
    },
  );
});

test("five results form one cited factual summary without a sixth work item or an extra inference", async () => {
  const labels = ["Blue", "Gold", "Violet", "Grey", "Green"];
  const common = "Dispatch one independent task per workspace.";
  const lines = Object.fromEntries(labels.map((name) => [name, name + ": check release.md."]));
  const text = [common, ...Object.values(lines), "Finally report the workspace results."].join("\n\n");
  const requests = Object.fromEntries(labels.map((key) => [key, []]));
  const summaries = labels.map((name) => name + " read release.md. It records signed release 03.");
  await local(
    (data) => {
      if (planning(data)) return answer(proposal(Object.fromEntries(labels.map((name) => [name, name])), lines));
      if (scope(data)) return scope(data);
      assert.ok(!/HyperSynthesisAdvice|SynthesisReview/.test(system(data)) && !reviewing(data));
      const selected = labels.filter((name) => JSON.stringify(data.messages).includes(lines[name]));
      assert.equal(selected.length, 1);
      const [name] = selected;
      const seen = observations(data);
      requests[name].push(seen.length);
      if (!seen.length) return tool("read_file", { path: "release.md" });
      assert.equal(seen[0].text.trim(), note.trim());
      if (seen.length === 1)
        return assurance(["Dispatch one independent task for this workspace.", lines[name]], "release.md");
      const summary = summaries[labels.indexOf(name)];
      if (seen.length === 2) return tool("report_to_coordinator", { kind: "result", summary });
      return answer(summary);
    },
    async (client, { root, endpoint, calls }) => {
      const folders = Object.fromEntries(labels.map((name) => [name, join(root, name)]));
      const { path, goal, urls } = await begin(client, endpoint, folders, text);
      for (const url of Object.values(urls)) {
        const task = await wait(client, url, (item) => item.run_id);
        assert.equal((await finished(client, task.run_id)).status, "succeeded");
      }
      const result = await client.get(path);
      assert.equal(result.closure, "completed");
      assert.equal(result.work_item_count, 5);
      assert.equal(result.completion.outcome_count, 7);
      const items = (await client.get(outcomes(path, result.completion.id))).items;
      assert.equal(items.filter((r) => r.state === "local_verified").length, 6);
      const shared = items.filter((r) => r.peer_evidence);
      assert.equal(shared.length, 1);
      assert.equal(shared[0].requirement, common);
      assert.equal(shared[0].peer_evidence.length, 4);
      assert.deepEqual(new Set(result.synthesis.citations.map((c) => c.quote)), new Set(summaries));
      for (const citation of result.synthesis.citations) assert.deepEqual(citation.claim_numbers, [1]);
      for (const seen of Object.values(requests)) assert.deepEqual(seen, [0, 1, 2, 3]);
      assert.equal(calls.length, 26);
      const [batch] = await updates(client, goal, "execution_summary");
      assert.equal(batch.execution_summary.length, 5);
      assert.equal((await updates(client, goal, "final")).length, 1);
    },
  );
});
