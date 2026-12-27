// Explicit recovery acts on the confirmed pause. Unknown provider effects are
// exercised separately by the native service compatibility tests.
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";

export async function continueBrowserRun(request, runID) {
  let current = await request("/runs/" + runID);
  const settleBy = Date.now() + 30000;
  while (current.status === "running" && Date.now() < settleBy) {
    await sleep(150);
    current = await request("/runs/" + runID);
  }
  assert.equal(current.status, "paused", current.reason);
  assert.equal(current.id, runID);
  assert.equal(current.checkpoint_sync, "confirmed");
  assert.ok(current.checkpoint_ref?.checkpoint_id);
  const before = await request("/runs/" + current.id + "/operations?limit=100");
  const started = performance.now();
  await request(
    "/runs/" + current.id + "/cancel",
    {
      expected_version: current.version,
      expected_generation: current.generation,
    },
    current.version,
  );
  const snapshot = {
    before: before.items,
    cancelRequestMs: performance.now() - started,
  };
  const deadline = Date.now() + 30000;
  let cancelled;
  do {
    await sleep(200);
    cancelled = await request("/runs/" + current.id);
  } while (["running", "paused", "cancelling"].includes(cancelled.status) && Date.now() < deadline);
  assert.equal(cancelled.status, "cancelled", cancelled.reason);
  assert.equal(cancelled.id, runID);
  assert.equal(cancelled.generation, current.generation);
  assert.equal(cancelled.checkpoint_sync, "confirmed");
  assert.deepEqual(cancelled.checkpoint_ref, current.checkpoint_ref);
  const accepted = await request(
    "/runs/" + cancelled.id + "/resume",
    {
      expected_version: cancelled.version,
      expected_generation: cancelled.generation,
      checkpoint_ref: cancelled.checkpoint_ref,
      action: "continue",
    },
    cancelled.version,
  );
  assert.equal(accepted.run_id, runID);
  assert.equal(accepted.generation, current.generation);
  return { ...snapshot, resumed: true, acceptedVersion: accepted.version };
}
