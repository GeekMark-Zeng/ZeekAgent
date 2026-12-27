import assert from "node:assert/strict";
import test from "node:test";
import {
  answer,
  body,
  finished,
  inspectPolicy,
  launch,
  local,
  planning,
  reviewing,
  scope,
  tool,
} from "../coordination/scenario.mjs";

test("an admitted follow-up receives binding gaps but never the earlier reviewer's answer", async () => {
  const starts = [];
  await local(
    (input, _, folder) => {
      const selection = scope(input);
      if (selection) return selection;
      if (!planning(input) && !reviewing(input))
        return answer("The read-only verification is pending.");
      if (reviewing(input)) {
        if (input.messages.at(-1).role !== "tool")
          starts.push(body(input.messages[1]));
        else if (starts.length === 1) {
          return tool("report_missing_evidence", {
            reason: "Private narrative from the first reviewer.",
          });
        }
      }
      return inspectPolicy(input, folder);
    },
    async (client, ctx) => {
      const source = await launch(client, ctx);
      const run = await finished(client, source.task.run_id);
      assert.equal(starts.length, 2);
      assert.equal(starts[0].evidence_gaps, undefined);
      assert.ok(
        starts[1].evidence_gaps?.issues.includes("original"),
        "Missing assignment feedback",
      );
      assert.doesNotMatch(JSON.stringify(starts[1]), /Private narrative/);
      assert.deepEqual(starts[1].evidence_gaps.unbound_labels, ["p1"]);
      assert.equal(run.status, "succeeded", run.reason);
    },
  );
});
