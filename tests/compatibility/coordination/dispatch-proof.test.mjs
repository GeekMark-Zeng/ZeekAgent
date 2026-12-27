import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import {
  answer, body, finished, install, local, modelName, objective, observations,
  planned, planning, register, reviewing, scope, tasks, tool, updates, wait,
} from "./scenario.mjs";

const owner = "Quasar";
const sibling = "Satellite";
const assignment = "Send exactly one work item to the registered Quasar workspace and report the result.";
const product = "Implement double.mjs in Quasar and run an automated test of the result.";
const extra = "Write a separate note for Satellite.";
const paths = ["double.mjs", "double.test.mjs"];
const suite = `import test from "node:test";
import assert from "node:assert/strict";
import { double } from "./double.mjs";
test("double a value", () => { assert.equal(double(21), 42); });
`;
const conf = {
  harness_mode: "standard",
  model_ref: modelName,
  permission_level: "workspace_full",
  verification_strategy: "standard",
};
const stage = "The implementation is ready for testing.";
const result = "Observed 42 from the registered test.";

function proposal(multiple) {
  const proposals = [{ outcome: product, workspace_reference: owner }];
  const source = multiple ? [product, extra] : [assignment, product];
  if (multiple) proposals.push({ outcome: extra, workspace_reference: sibling });
  return {
    summary: "Run the specified checks.",
    proposals,
    dependencies: [],
    source_assignments: source.map((quote, i) => ({
      quote, owner_index: multiple ? i : 0, participant_indices: [multiple ? i : 0],
    })),
  };
}

async function dispatch(multiple) {
  const context = [];
  const dev = [
    tool("list_directory", { path: "." }),
    tool("write_file", { path: paths[0], content: "export const double = x => 2 * x;\n" }),
    tool("report_to_coordinator", { kind: "progress", summary: stage }),
    tool("write_file", { path: paths[1], content: suite }),
    tool("run_validation", { program: "node", argv: ["--test", paths[1]], input_paths: paths }),
    tool("report_to_coordinator", { kind: "result", summary: result }),
    answer(result),
  ];
  await local(
    (data) => {
      if (planning(data)) return answer(proposal(multiple));
      if (scope(data)) return scope(data);
      if (reviewing(data)) {
        const request = body(data.messages[1]);
        context.push({ start: request.task_start, receipts: request.current_execution });
        return tool("report_missing_evidence", { reason: "Stop at the review boundary." });
      }
      if (dev.length === 2) assert.equal(observations(data).at(-1).exit_code, 0);
      return dev.shift() ?? answer(result);
    },
    async (client, { folder, endpoint, root, check }) => {
      const epoch = await install(client, endpoint, true);
      const target = await register(client, folder, owner);
      if (multiple) {
        const second = join(root, sibling);
        await mkdir(second);
        const peer = await register(client, second, sibling);
        await client.patch("/workspaces/" + peer.id + "/hyperagent-policy", {
          database_epoch: epoch, intake: "paused",
        });
      }
      const text = multiple ? product + " " + extra : assignment + " " + product;
      const path = await objective(client, epoch, text, { execution_settings: conf });
      const goal = await planned(client, path);
      assert.equal(goal.planning.status, "proposed");
      const page = await wait(client, tasks + "?objective_id=" + goal.id, (p) =>
        p.items.some((i) => i.workspace_id === target.id && i.state === "dispatched"));
      const task = page.items.find((i) => i.workspace_id === target.id);
      const active = await wait(client, tasks + "/" + task.id, (v) => v.run_id);
      const run = await finished(client, active.run_id);
      check();
      assert.equal(run.status, "failed", "dispatch receipts never override a blocked review");
      assert.equal((await updates(client, goal.id, "stage")).length, 1);
      assert.ok(context.length);
      for (const { start, receipts } of context) {
        const link = start?.registered_workspace;
        assert.equal(link?.name, owner);
        assert.equal(link.work_item_id, task.id);
        assert.equal(link.dispatch_receipt.state, "delivered");
        assert.equal(link.dispatch_receipt.session_bound, true);
        assert.equal(link.dispatch_receipt.sole_work_item_for_input, !multiple);
        assert.deepEqual(link.reports_to_coordinator, ["progress", "result"]);
        assert.equal(link.developer_operations.file_edits, 2);
        assert.equal(link.developer_operations.snapshot_validations, 1);
        assert.equal(receipts.length, 1);
        assert.deepEqual(link.developer_operations.validation_process_ids, receipts.map((r) => r.process_id));
        assert.equal(start.empty_captured_subtrees, undefined);
        assert.doesNotMatch(JSON.stringify(link), /Satellite|Observed 42|implementation is ready/);
      }
    },
  );
}

test("a root-level review sees registered dispatch and handoff facts without a fabricated verdict", () => dispatch(false));
test("a second paused assignment precludes sole ownership without exposing another workspace", () => dispatch(true));
