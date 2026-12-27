import assert from "node:assert/strict";
import { mkdir, readdir, readFile, rename, writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import { join } from "node:path";
import test from "node:test";
import {
  answer,
  configure,
  finished,
  hyper,
  install,
  local,
  modelName,
  objective,
  objectives,
  observations,
  plan,
  planned,
  planning,
  register,
  row,
  scenario,
  schema,
  scope,
  tasks,
  tool,
  wait,
} from "./scenario.mjs";

function submit(client, epoch, text, goal, key) {
  const path = goal ? objectives + "/" + goal + "/inputs" : objectives;
  return client.post(path, { database_epoch: epoch, text }, key);
}

async function registration(client, receipt) {
  const path = objectives + "/" + receipt.objective_id + "/inputs?input_revision=" + receipt.input_revision;
  const item = schema("HyperInputSummary", row(await client.get(path)));
  assert.equal(item.delivery_state, "workspace_registration");
  assert.ok(!item.planning);
  assert.equal(item.workspace_registrations.length, 1);
  return item.workspace_registrations[0];
}

async function job(client, id) {
  const task = await wait(client, "/jobs/" + id, (j) => !["queued", "running"].includes(j.status));
  assert.equal(schema("Job", task).status, "succeeded");
  return task.result;
}

function place(client, epoch, source, path, { create = false, base, status = 202, key } = {}) {
  const body = {
    database_epoch: epoch,
    source_input_id: source.input_id,
    root_path: path,
    create_directory: create,
    ...(base && { base_path: base }),
  };
  return client.post(hyper + "/workspace-registrations", body, key, status);
}

test("creating a workspace by explicit chat instruction is idempotent across restarts", () =>
  scenario(null, async ({ restart, root }) => {
    const path = join(root, "yard with spaces!");
    const request = "\u8bf7\u5728\u201c" + path + "\u201d\u65b0\u5efa\u7a7a\u5de5\u4f5c\u533a\u3002";
    let epoch, created;
    await restart(async (client) => {
      epoch = await configure(client);
      created = await submit(client, epoch, request, null, "create");
      const pending = await registration(client, created);
      assert.equal((await job(client, pending.job_id)).outcome, "created");
      assert.deepEqual(await readdir(path), []);
      assert.deepEqual((await client.get("/sessions")).items, []);
    });
    await restart(async (client) => {
      assert.deepEqual(await submit(client, epoch, request, null, "create"), created);
      const complete = await registration(client, created);
      assert.equal(complete.status, "succeeded");
      assert.equal(complete.outcome, "created");
      assert.equal(complete.root_path, path);
      const follow = await submit(client, epoch, 'Register the workspace at "' + path + '".', created.objective_id);
      const second = await place(client, epoch, follow, path);
      assert.equal((await job(client, second.job_id)).outcome, "reused");
      assert.deepEqual(await registration(client, created), complete);
      assert.equal((await registration(client, follow)).workspace_id, complete.workspace_id);
      assert.equal(row(await client.get(objectives)).directory_status, "reused");
    });
  }));

test("existing workspace placement is idempotent without starting a session", () =>
  local(null, async (client, { folder }) => {
    const epoch = await configure(client);
    const source = await submit(client, epoch, 'Inspect the inventory in the workspace "' + folder + '".');
    const ensure = () => place(client, epoch, source, folder, { key: "ensure" });
    const accepted = await ensure();
    assert.deepEqual(await ensure(), accepted);
    assert.equal((await job(client, accepted.job_id)).outcome, "registered");
    assert.equal((await client.get("/workspaces")).items.length, 1);
    assert.deepEqual((await client.get("/sessions")).items, []);
  }));

test("a relative leaf is valid only under the parent the user identified", () =>
  local(null, async (client, { root, folder }) => {
    const epoch = await configure(client);
    const source = await submit(
      client,
      epoch,
      'Create an empty workspace named "Harbor" relative to "' + folder + '".',
    );
    await place(client, epoch, source, "Harbor", { create: true, base: root, status: 403 });
    const accepted = await place(client, epoch, source, "Harbor", { create: true, base: folder });
    assert.equal((await job(client, accepted.job_id)).outcome, "created");
    assert.deepEqual(await readdir(join(folder, "Harbor")), []);
    assert.ok(!existsSync(join(root, "Harbor")));
  }));

for (const phrase of [
  "Do not create an empty workspace at ",
  "Use the workspace at ",
  "Example: Create an empty workspace at ",
  "Create the workspace at ",
]) {
  test("a path reference cannot grant creation via " + phrase.trim(), () =>
    local(null, async (client, { root }) => {
      const epoch = await configure(client);
      const folder = join(root, "ledger");
      const mismatch = phrase.startsWith("Create ");
      const source = await submit(client, epoch, phrase + folder + (mismatch ? "-other." : "."));
      const blocked = await place(client, epoch, source, folder, { create: true, status: 403 });
      assert.equal(
        blocked.error.details.reason,
        mismatch ? "path_not_in_user_input" : "directory_creation_not_authorized",
      );
      assert.ok(!existsSync(folder));
    }),
  );
}

test("registering a missing path does not advance an existing goal or create directories", () =>
  local(null, async (client, { root }) => {
    const epoch = await configure(client);
    const original = await submit(client, epoch, "Assess the release risk.");
    const missing = join(root, "unknown");
    const source = await submit(
      client,
      epoch,
      'Register the workspace at "' + missing + '".',
      original.objective_id,
    );
    const item = await registration(client, source);
    assert.equal(item.status, "failed");
    assert.equal(item.reason, "directory_missing");
    const goal = await client.get(objectives + "/" + original.objective_id);
    assert.equal(goal.input_revision, original.input_revision);
    assert.ok(!goal.directory_status && !existsSync(missing));
  }));

test("registration cannot replace an existing file", () =>
  local(null, async (client, { root }) => {
    const path = join(root, "existing-file");
    await writeFile(path, "owner data");
    const epoch = await configure(client);
    const source = await submit(client, epoch, 'Register the workspace at "' + path + '".');
    const rejected = await place(client, epoch, source, path, { status: 422 });
    assert.equal(rejected.error.details.reason, "not_directory");
    assert.deepEqual((await client.get("/workspaces")).items, []);
    assert.equal(await readFile(path, "utf8"), "owner data");
  }));

test("the service profile cannot be registered as a project", () =>
  local(null, async (client, { profile }) => {
    const epoch = await configure(client);
    const source = await submit(client, epoch, 'Register the workspace at "' + profile + '".');
    await place(client, epoch, source, profile, { status: 403 });
    assert.deepEqual((await client.get("/workspaces")).items, []);
  }));

for (const create of [false, true]) {
  test(
    "planning an exact " + (create ? "new" : "existing") + " project resolves exactly one path before dispatch",
    async () => {
      let text, target;
      await local(
        () => answer(plan(text, target)),
        async (client, { root, endpoint }) => {
          target = join(root, "Inventory");
          if (!create) await mkdir(target);
          text = create
            ? 'Create an empty workspace at "' + target + '", then review the ledger.'
            : 'Check the ledger in "' + target + '".';
          const path = await objective(client, await install(client, endpoint), text);
          assert.equal((await planned(client, path)).planning.status, "proposed");
          const [link] = row(await client.get(path + "/inputs")).workspace_registrations;
          const receipt = await job(client, link.job_id);
          assert.equal(receipt.outcome, create ? "created" : "registered");
          const choice = row(await client.get(path + "/target-resolutions"));
          assert.equal(choice.basis, "path");
          assert.equal(choice.workspace.id, receipt.workspace_id);
          assert.ok(choice.work_item_id);
          const goal = await client.get(path);
          assert.equal(goal.work_item_count, 1);
          assert.ok(!goal.directory_status);
          assert.deepEqual((await client.get("/sessions")).items, []);
        },
      );
    },
  );
}

test("a directory replaced during planning has no authority", async () => {
  const prompt = (folder) => 'Check the ledger in "' + folder + '".';
  await local(
    async (_, __, folder, root) => {
      await rename(folder, join(root, "Original"));
      await mkdir(folder);
      return answer(plan(prompt(folder), folder));
    },
    async (client, { endpoint, folder }) => {
      const path = await objective(client, await install(client, endpoint), prompt(folder));
      assert.equal((await planned(client, path)).planning.status, "proposed");
      const [entry] = row(await client.get(path + "/inputs")).workspace_registrations;
      const done = await wait(client, "/jobs/" + entry.job_id, (j) => !["queued", "running"].includes(j.status));
      assert.equal(done.status, "failed");
      assert.deepEqual((await client.get("/workspaces")).items, []);
      assert.deepEqual((await client.get(tasks)).items, []);
    },
  );
});

for (const action of ["accept", "ignore", "stale"]) {
  test("workspace description requires a versioned decision: " + action, async () => {
    const prompt = (folder) => 'Check the inventory guide in "' + folder + '".';
    await scenario(
      (data, _, folder) => {
        if (planning(data)) return answer(plan(prompt(folder), folder));
        const keep = scope(data);
        if (keep) return keep;
        const count = observations(data).length;
        if (!count) return tool("read_file", { path: "guide.txt" });
        if (count === 1)
          return tool("report_to_coordinator", {
            kind: "result",
            summary: "Inventory counts were documented.",
            workspace_purpose: "Inventory tracker",
          });
        return answer("The inventory guide lists counts.");
      },
      async ({ restart, folder, endpoint }) => {
        let path, evidence;
        await restart(async (client) => {
          const epoch = await install(client, endpoint, true);
          await writeFile(join(folder, "guide.txt"), "Inventory counts");
          const workspace = await register(client, folder);
          const goal = await objective(client, epoch, prompt(folder), {
            execution_settings: {
              model_ref: modelName,
              harness_mode: "standard",
              verification_strategy: "standard",
            },
          });
          const { id } = await planned(client, goal);
          const task = row(
            await wait(client, tasks + "?objective_id=" + id, (p) => p.items[0]?.state === "dispatched"),
          );
          const detail = await client.get(tasks + "/" + task.id);
          await finished(client, detail.run_id);
          path = hyper + "/workspaces/" + workspace.id + "/profile";
          const view = await client.fetch(path);
          const data = schema("HyperWorkspaceProfileReview", await view.json());
          assert.equal(data.state, "review_needed");
          assert.ok(!data.description);
          const [suggestion] = data.suggestions;
          evidence = suggestion.source;
          const body = {
            database_epoch: data.database_epoch,
            decision: action === "ignore" ? "ignore" : "accept",
            source_id: evidence.id,
            source_version: evidence.version,
            source_digest: action === "stale" ? "sha256:" + "0".repeat(64) : evidence.digest,
          };
          const receipt = await client.post(
            path + "/suggestions/" + suggestion.id + "/decide",
            body,
            undefined,
            action === "stale" ? 409 : 200,
            { etag: view.headers.get("etag") },
          );
          if (action !== "stale") schema("HyperPurposeDecisionReceipt", receipt);
          if (action === "ignore") assert.equal(receipt.version, data.version);
        });
        await restart(async (client) => {
          const result = schema("HyperWorkspaceProfileReview", await client.get(path));
          if (action === "accept") {
            assert.equal(result.state, "verified");
            assert.equal(result.description, "Inventory tracker");
            assert.equal(result.verified_source.id, evidence.id);
            assert.deepEqual(result.suggestions, []);
          } else if (action === "ignore") {
            assert.equal(result.state, "unverified");
            assert.deepEqual(result.suggestions, []);
          } else assert.ok(!result.description);
        });
      },
    );
  });
}
