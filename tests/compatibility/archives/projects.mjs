// Stage five projects through ordinary workspace tools. The coordinator owns
// the final factual summary. No status flag or receipt is seeded in storage.
import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import { parseArgs } from "node:util";
import {
  answer,
  body,
  finished,
  names,
  outcomes,
  planning,
  reviewing,
  row,
  schema,
  scope,
  system,
  tool,
  updates,
  wait,
} from "../coordination/scenario.mjs";
import { controlled, results } from "./lab.mjs";
import { dispatch, parallelism, readRun } from "./cohort.mjs";
import { digest, readRegular } from "./inputs.mjs";
import { batchCases, reviewProject, summary } from "./project-actions.mjs";
import { projectFiles } from "./project-inputs.mjs";
import { referenceProjects } from "./samples.mjs";

function propose({ duties }) {
  return answer({
    summary:
      Object.keys(duties).length === 1
        ? "Verify the offline dependency board."
        : "Verify five offline project deliveries.",
    proposals: Object.keys(duties).map((name) => ({ outcome: "Deliver " + name, workspace_reference: name })),
    source_assignments: Object.values(duties).map((quote, i) => ({ quote, owner_index: i, participant_indices: [i] })),
    dependencies: [],
  });
}

export function projectModel(data, trace) {
  const { projects } = data;
  const steps = new Map();
  for (const item of Object.values(projects)) {
    const writes = Object.entries(item.files).map(([path, content]) => ({
      name: "write_file",
      args: { path, content },
    }));
    steps.set(item.name, [...writes, ...batchCases(item, { missingKeyboard: data.missingKeyboard })]);
  }
  return (input) => {
    assert.doesNotMatch(system(input), /HyperSynthesisAdvice|SynthesisReview/);
    if (planning(input)) {
      trace.plans++;
      return propose(data);
    }
    const selection = scope(input);
    if (selection) {
      trace.scopes++;
      return selection;
    }
    const independent = reviewing(input);
    const packet = independent ? body(input.messages[1]) : null;
    if (data.missingKeyboard && trace.reviewed.size) {
      return independent
        ? tool("report_missing_evidence", { reason: "No narrow keyboard receipt was recorded." })
        : answer("Only pointer controls were tested in the narrow browser.");
    }
    const info = JSON.stringify(independent ? packet.assigned : input.messages);
    const chosen = Object.keys(projects).filter((name) => info.includes(name));
    const name = row({ items: chosen });
    const item = projects[name];
    if (independent) {
      const observed = packet.current_execution;
      const counts = observed.map((r) => r.tests.length + "/" + r.browser_steps.length);
      const details = [name, "receipt counts", ...counts, "coverage", ...packet.coverage.map((r) => r.id)];
      assert.ok(!trace.reviewed.has(name), "Duplicate independent verification: " + details.join(" "));
      const ids = trace.completed.get(name);
      assert.ok(ids, "Workspace did not report its test results before verification");
      assert.deepEqual(new Set(observed.map((r) => r.process_id)), new Set(ids), details.join(" "));
      assert.equal(observed.length, ids.length);
      trace.tests += observed.reduce((n, run) => n + run.tests.length, 0);
      trace.browsers += observed.filter((r) => r.browser_steps.length).length;
      trace.reviewed.add(name);
      if (item.title === "LumenBoard") trace.contract = packet;
      return reviewProject(item, packet, ids);
    }
    const seen = results(input),
      index = seen.length;
    const actions = steps.get(name);
    assert.ok(index <= actions.length + 1, "Unexpected replay or extra action in " + name);
    if (index) {
      const receipt = seen.at(-1);
      const previous = actions[index - 1]?.name ?? "report_to_coordinator";
      assert.ok(!receipt.error, name + " rejected " + previous);
      assert.ok(receipt.exit_code == null || receipt.exit_code === 0, name + " failed " + previous);
    }
    if (index < actions.length) {
      const action = actions[index];
      assert.ok(names(input).has(action.name), action.name + " not offered to this task");
      return tool(action.name, action.args);
    }
    const receipts = seen.slice(Object.keys(item.files).length, actions.length);
    assert.ok(receipts.length > 0 && receipts.every((o) => o.exit_code === 0 && o.process_id));
    const message = summary(item);
    if (index === actions.length) {
      assert.ok(names(input).has("report_to_coordinator"), "Reporting not offered to this task");
      assert.ok(!trace.completed.has(name), "Repeated project reporting: " + name);
      trace.completed.set(
        name,
        receipts.map((o) => o.process_id),
      );
      return tool("report_to_coordinator", { kind: "result", summary: message });
    }
    return answer(message);
  };
}
async function assignments(client, group, ending) {
  const state = await client.get(group.path);
  const page = schema("HyperRequirementPage", await client.get(group.path + "/requirements"));
  assert.equal(page.items.length, 6);
  const shared = row({ items: page.items.filter((r) => r.participants.length === 5) });
  assert.equal(shared.separate_acceptance, true);
  assert.deepEqual(state.synthesis.requirements, [ending]);
  return state;
}

function requireBrowserContract(packet) {
  const criteria = new Set(packet.checks.map((row) => row.viewport + "/" + row.kind));
  for (const view of ["desktop", "narrow"]) {
    for (const kind of ["keyboard", "backup_restore"]) {
      assert.ok(criteria.has(view + "/" + kind), "Missing browser check " + view + "/" + kind);
    }
  }
  assert.ok(packet.coverage.some((row) => row.id === "saved_backup_recovery"));
}

async function accepted(client, group, source, samples, folders) {
  const { path } = group;
  const state = schema("HyperObjectiveDetail", await client.get(path));
  assert.equal(state.closure, "completed");
  assert.equal(state.completion.outcome_count, 7);
  const delivery = async () =>
    schema("HyperDeliveryOutcomePage", await client.get(outcomes(path, state.completion.id))).items;
  const rows = await delivery();
  assert.equal(rows.filter((r) => r.state === "local_verified").length, 6);
  assert.equal(rows.filter((r) => r.state === "coordinator_verified").length, 1);
  assert.deepEqual(new Set(rows.map((r) => r.requirement)), new Set(source.request.split("\n\n")));
  assert.equal(
    rows.reduce((n, row) => n + (row.peer_evidence ?? []).length, 0),
    4,
  );
  assert.deepEqual(state.synthesis.requirements, [source.ending]);
  assert.deepEqual(
    new Set(state.synthesis.citations.map((c) => c.quote)),
    new Set(Object.values(source.projects).map(summary)),
  );
  const notices = (kind) => updates(client, state.id, kind);
  const { execution_summary: items } = row({ items: await notices("execution_summary") });
  assert.equal(items.length, 5);
  assert.ok(items.every((i) => i.verification_status === "completed"));
  assert.equal((await notices("final")).length, 1);
  const progress = await notices("milestone");
  assert.deepEqual(new Set(progress.map((p) => p.source.task_id)), new Set(items.map((t) => t.task_id)));
  assert.equal(progress.length, 5);
  assert.equal((await notices("workspace_report")).length, 5);
  for (const [name, project] of Object.entries(source.projects)) {
    for (const [file, text] of Object.entries(project.files)) {
      assert.equal(
        digest(readRegular(folders[name], file, 65535)),
        digest(text),
        name + " produced an unexpected " + file,
      );
    }
  }
  const overlap = await parallelism(client, state, samples, "five_projects");
  await client.patch("/workspaces/" + items[0].workspace_id, { archived: true });
  assert.equal((await client.get(path)).closure, "open");
  const stale = await delivery();
  for (const [label, count] of [
    ["local_verified", 4],
    ["evidence_stale", 2],
    ["review_required", 1],
  ]) {
    assert.equal(stale.filter((r) => r.state === label).length, count);
  }
  assert.ok(stale.every((r) => !r.synthesis));
  return overlap;
}

async function replay(source, automatic) {
  const trace = { plans: 0, scopes: 0, reviewed: new Set(), completed: new Map(), tests: 0, browsers: 0 };
  const folders = {};
  const result = await controlled(
    async (root) => {
      for (const name of Object.keys(source.projects)) {
        folders[name] = join(root, "ZeekTest", name);
        await mkdir(folders[name], { recursive: true });
      }
      return projectModel(source, trace);
    },
    async (client, { endpoint, check }) => {
      const group = await dispatch(client, endpoint, folders, source.request, { automatic });
      assert.equal(trace.plans, 1);
      const origin = { source: source.reference ? "reference" : "archive" };
      if (!automatic) {
        await assignments(client, group, source.ending);
        return { ...origin, mode: "plan", workspaces: 5, shared_owners: 5 };
      }
      if (source.missingKeyboard) {
        const url = row({ items: Object.values(group.urls) });
        const task = await wait(client, url, (t) => t.run_id);
        const run = await finished(client, task.run_id, 40_000);
        check();
        assert.equal(trace.browsers, 2);
        assert.equal(trace.tests, 4);
        const state = await client.get(group.path);
        assert.equal(state.closure, "open", "Narrow screen pointer clicks are not keyboard evidence");
        assert.ok(!state.completion);
        assert.notEqual(run.phases.find((p) => p.details.reports)?.details.reports.acceptance.report.status, "passed");
        assert.deepEqual(await updates(client, state.id, "final"), []);
        requireBrowserContract(trace.contract);
        return {
          ...origin,
          mode: "missing-keyboard",
          browsers: trace.browsers,
          tests: trace.tests,
          closure: state.closure,
        };
      }
      const samples = [];
      for (const url of Object.values(group.urls)) samples.push(await readRun(client, url, "workspace_full", 40_000));
      check();
      assert.equal(trace.scopes, 5);
      assert.equal(trace.reviewed.size, 5);
      const processes = [...trace.completed.values()].flat();
      assert.equal(processes.length, 8);
      assert.equal(new Set(processes).size, 8);
      const files = Object.values(source.projects).reduce((n, project) => n + Object.keys(project.files).length, 0);
      assert.equal(files, 24);
      assert.equal(trace.tests, 37);
      assert.equal(trace.browsers, 2);
      if (source.reference) requireBrowserContract(trace.contract);
      const overlap = await accepted(client, group, source, samples, folders);
      return {
        ...origin,
        mode: "execute",
        files,
        tests: trace.tests,
        browsers: trace.browsers,
        processes: processes.length,
        outcomes: 7,
        work_item_parallelism: overlap,
      };
    },
    { browser: automatic },
  );
  if (!source.missingKeyboard) assert.equal(result.local_requests, automatic ? 53 : 1);
  return result;
}

export function narrowControl(source) {
  assert.ok(source.reference, "Missing-keyboard controls are only available on reference projects");
  const board = row({ items: Object.values(source.projects).filter((p) => p.title === "LumenBoard") });
  const name = board.name;
  const request = source.duties[name];
  return {
    reference: true,
    missingKeyboard: true,
    request,
    duties: { [name]: request },
    projects: {
      [name]: {
        ...board,
        summary: "desktop keys and narrow pointer controls only, with backup recovery in both views",
      },
    },
  };
}

async function main() {
  const { values } = parseArgs({
    options: {
      archive: { type: "string" },
      mode: { type: "string" },
      reference: { type: "boolean" },
      help: { type: "boolean" },
    },
  });
  if (values.help) {
    console.log("node tests/compatibility/archives/projects.mjs (--reference | --archive DIR) [--mode plan|execute]");
    console.log("node tests/compatibility/archives/projects.mjs --reference --mode missing-keyboard");
    console.log(
      "Archive mode requires the sealed request and all 24 inputs under .dev. Reference results use new fixtures.",
    );
    return;
  }
  assert.ok(!values.reference || !values.archive, "Select one replay source");
  const archive = values.archive ?? process.env.ZEEK_NATIVE_BATCH_FIXTURE;
  assert.ok(values.reference || archive, "Supply --archive DIR or explicitly select --reference");
  const source = values.reference ? referenceProjects() : projectFiles(archive);
  if (values.mode === "missing-keyboard") {
    console.log(JSON.stringify(await replay(narrowControl(source), true)));
    return;
  }
  const modes = ["plan", "execute"];
  if (values.mode) assert.ok(modes.includes(values.mode), "Invalid replay mode");
  for (const mode of values.mode ? [values.mode] : modes) {
    const result = await replay(source, mode === "execute");
    if (!source.reference) projectFiles(archive);
    console.log(JSON.stringify(result));
  }
}
if (import.meta.main) await main();
