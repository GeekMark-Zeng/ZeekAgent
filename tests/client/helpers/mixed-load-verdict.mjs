import assert from "node:assert/strict";

// Cold service startup is separate from ready-to-use application responsiveness.
export function assertMixedResponsiveness(phases) {
  const ready = phases.filter((phase) => phase.phase !== "startup");
  assert(
    ready.length >= 3,
    "Measure history, simultaneous work, and browser interaction.",
  );
  for (const phase of ready) {
    assert.equal(phase.nodeAccess, "undefined:undefined");
    assert.deepEqual(phase.bridge.errors, []);
    assert(phase.eventLoop.p95 < 50, `${phase.phase}: main-loop P95`);
    assert(phase.eventLoop.max < 250, `${phase.phase}: main-loop stall`);
    assert(
      phase.bridge.window.count > 0 && phase.bridge.window.p95 < 100,
      `${phase.phase}: window IPC`,
    );
    assert(
      phase.bridge.control.count > 0 && phase.bridge.control.p95 < 250,
      `${phase.phase}: control request`,
    );
  }
  assert.equal(Math.max(...phases.map((phase) => phase.browserPeak)), 5);
  const samples = ready.flatMap((phase) => phase.samples);
  assert(
    samples.some((sample) => sample.render.messages >= 480),
    "Long transcript was not opened.",
  );
  const rows = Math.max(...samples.map((sample) => sample.render.rows));
  assert(
    rows > 0 && rows < 200,
    "Large Diff must retain bounded visible rows.",
  );
  assert(
    samples.every((sample) =>
      sample.processes
        .filter((process) => process.type === "Tab")
        .every((process) => process.sandboxed === true),
    ),
  );
}
