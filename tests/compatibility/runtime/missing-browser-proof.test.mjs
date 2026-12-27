// A genuine, green graph suite is not evidence of interaction in a browser.
// Exercise the full public assignment, review and delivery path in a fresh store.
import assert from "node:assert/strict";
import test from "node:test";
import {
  answer,
  body,
  finished,
  install,
  local,
  modelName,
  objective,
  plan,
  planned,
  planning,
  register,
  reviewing,
  row,
  scope,
  tasks,
  tool,
  updates,
  wait,
} from "../coordination/scenario.mjs";
import { batchCases } from "../archives/project-actions.mjs";
import { referenceProjects } from "../archives/samples.mjs";
import { results } from "../archives/lab.mjs";

const requests = {
  "HTML keyboard and saved backup recovery":
    "Build an offline HTML dependency board for desktop and narrow screens with keyboard controls " +
    "and saved backup recovery after corruption and run its automated tests.",
  "explicit desktop and narrow browser workflow":
    "Build an offline page in index.html. Verify the real browser workflow on desktop and narrow screens " +
    "including keyboard control. Export the populated JSON, corrupt the current browser save, preserve its " +
    "unreadable contents on reload, import the original backup and prove the data survives another reload.",
};
const evidence = "The graph core has four passing unit tests. Browser and backup behavior were not exercised.";

function unitReport(packet, project, process) {
  const suite = row({ items: packet.current_execution });
  assert.equal(suite.process_id, process);
  assert.equal(suite.tests.length, 4);
  assert.deepEqual(suite.browser_steps, []);
  const common = { status: "passed", dependency_paths: Object.keys(project.files), process_ids: [suite.process_id] };
  const assertions = suite.tests.map((test_name) => ({
    process_id: suite.process_id,
    test_name,
    test_path: "tests/core.test.js",
  }));
  const item = (subject) => ({
    ...common,
    requirement: subject.requirement,
    evidence_kind: "execution",
    evidence,
    scenario: {
      given: "A generated task graph.",
      when: "Execute its unit tests.",
      then: "The scheduler computes a valid critical path.",
      observed: evidence,
      oracle: "The longest chain determines task duration.",
      assertions,
    },
  });
  // Supply all labels, criteria and policy rows. Only the evidence type is wrong.
  const claims = packet.assigned.map((subject) => ({
    ...item(subject),
    criterion_id: subject.criterion_id,
    source_passage_ids: [subject.label],
  }));
  for (const rule of packet.checks) {
    if (!claims.some((r) => r.criterion_id === rule.id)) claims.push({ ...item(rule), criterion_id: rule.id });
  }
  for (const rule of packet.coverage) claims.push({ ...item(rule), coverage_id: rule.id });
  return tool("submit_verification", {
    ...common,
    findings: [],
    affected_paths: packet.changed_files,
    summary: evidence,
    acceptance_items: claims,
  });
}

for (const [subject, request] of Object.entries(requests)) {
  test(subject + " cannot close on graph unit tests alone", async () => {
    const project = referenceProjects().projects["LumenBoard-0001"];
    const actions = Object.entries(project.files).map(([path, content]) => ({
      name: "write_file",
      args: { path, content },
    }));
    actions.push(batchCases(project)[0]);
    let folder,
      text,
      process,
      attempts = 0;
    await local(
      (input) => {
        if (planning(input)) return answer(plan(text, folder, "Build and test the dependency board"));
        const keep = scope(input);
        if (keep) return keep;
        if (reviewing(input)) {
          assert.ok(process);
          if (++attempts > 1) return tool("report_missing_evidence", { reason: evidence });
          return unitReport(body(input.messages[1]), project, process);
        }
        if (process) return answer(evidence);
        const receipts = results(input);
        if (receipts.length < actions.length) {
          const next = actions[receipts.length];
          return tool(next.name, next.args);
        }
        const suite = receipts.at(-1);
        assert.equal(suite.exit_code, 0);
        assert.ok(suite.process_id);
        process = suite.process_id;
        return answer(evidence);
      },
      async (client, ctx) => {
        folder = ctx.folder;
        text = 'In "' + folder + '", ' + request;
        const epoch = await install(client, ctx.endpoint, true);
        await register(client, folder);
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
        const queue = await wait(client, tasks + "?objective_id=" + goal.id, (p) => p.items.length === 1);
        const first = await wait(client, tasks + "/" + row(queue).id, (t) => t.run_id);
        const run = await finished(client, first.run_id);
        ctx.check();
        assert.ok(process && attempts > 0, "The real suite must reach independent assessment");
        const report = run.phases.find((p) => p.details.reports)?.details.reports.acceptance.report;
        assert.notEqual(report?.status, "passed", "Core unit tests cannot substantiate browser behavior");
        const result = await client.get(path);
        assert.equal(result.closure, "open");
        assert.ok(!result.completion);
        assert.deepEqual(await updates(client, goal.id, "final"), []);
      },
    );
  });
}
