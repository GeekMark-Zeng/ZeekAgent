import test from "node:test";
import assert from "node:assert/strict";
import { complete, peaks, serviceCounters, summary, verifyRestart } from "./measurements.mjs";

test("a clean marker cannot hide an early service exit", async () => {
  await assert.rejects(
    complete({ exited: true }, () => {}, 10_000),
    /early/,
  );
});

test("a failed host shutdown rejects the sample even with a cleanup marker", async () => {
  const host = { exit: Promise.resolve({ code: 7 }), kill: () => assert.fail() };
  await assert.rejects(
    complete(host, () => {}, 12_000),
    /code 7/,
  );
});

test("a timed out host is reaped through the same exit promise before reporting failure", async () => {
  const done = Promise.withResolvers();
  let drained = false;
  const host = {
    exit: done.promise.then(() => {
      drained = true;
    }),
    kill: () => setImmediate(done.resolve),
  };
  await assert.rejects(
    complete(host, () => {}, 1),
    /timed out/,
  );
  assert.equal(drained, true);
});

const counters = {
  writes: { dropped: 0 },
  memory: { heap: { default_allocated: 123, default_committed: 456 }, sqlite_bytes: 37 },
};
test("missing native counters invalidate the run", () => {
  for (const problem of ["default_allocated", "default_committed", "sqlite_bytes"]) {
    const bad = structuredClone(counters);
    delete (problem === "sqlite_bytes" ? bad.memory : bad.memory.heap)[problem];
    assert.throws(() => serviceCounters(bad), /counter/);
  }
  assert.deepEqual(serviceCounters(counters).memory, counters.memory);
});

test("lost write samples invalidate the run", () => {
  assert.throws(() => serviceCounters({ ...counters, writes: { dropped: 1 } }), /write/);
});

test("sampled memory peaks count the driver once, at the same instant as browser and service", () => {
  const window = peaks(10);
  const point = (n) => ({ WorkingSetSize: n, PagefileUsage: n + 2 });
  window.add({ service: point(10), driver: point(30), browser: point(5) }, 55);
  window.add(null, 105);
  window.add({ service: point(20), driver: point(10), browser: point(8) }, 155);
  assert.deepEqual(window.result(), {
    samples: 2,
    max_gap_ms: 100,
    WorkingSetSize: 28,
    PagefileUsage: 32,
    with_driver: { WorkingSetSize: 45, PagefileUsage: 51 },
  });
});

test("an unavailable process counter is not counted as zero", () => {
  assert.throws(() => peaks(0).add({ service: {}, driver: {}, browser: {} }, 0), /counter/);
});

test("an entirely unstable process tree invalidates the sample", () => {
  assert.throws(() => peaks(0).result(), /samples/);
});

test("latency uses nearest ranks for high percentiles", () => {
  assert.deepEqual(summary(Array.from({ length: 20 }, (_, i) => 20 - i)), {
    p50_ms: 10,
    p95_ms: 19,
    p99_ms: 20,
    max_ms: 20,
    samples: 20,
  });
});

test("replaying a completed board after restart must not contact the model again", async () => {
  const model = { count: 41 };
  await assert.rejects(
    verifyRestart(
      "goal",
      model,
      async () => {
        model.count++;
        return { objective_id: "goal" };
      },
      async () => ({ closure: "completed" }),
    ),
    /model/,
  );
});
