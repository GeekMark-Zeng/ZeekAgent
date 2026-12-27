import test from "node:test";
import assert from "node:assert/strict";
import { controlledDates, intersection } from "./cohort.mjs";
import { manifest } from "./inputs.mjs";

test("an ISO timestamp keeps its timezone and sub-millisecond ordering", () => {
  assert.deepEqual(
    controlledDates({
      created_at: "2026-12-23T10:10:10.100425+08:00",
      updated_at: "2026-12-23T02:10:10.100582Z",
    }).map((v) => v - Date.parse("2026-12-23T02:10:10Z") * 1000),
    [100425, 100582],
  );
  assert.throws(() => controlledDates({ created_at: "2026-12-23T10:10:10", updated_at: "2026-12-23T10:10:11" }));
});

test("a shared end and start does not count as overlapping main agents", () => {
  assert.equal(
    intersection([
      [0, 50],
      [50, 100],
    ]).peak,
    1,
  );
  const observed = intersection([
    [220, 260],
    [0, 120],
    [40, 65],
    [50, 80],
    [65, 90],
  ]);
  assert.equal(observed.peak, 3);
  assert.deepEqual(observed.peak_interval_us, [50, 65]);
  assert.deepEqual(observed.peak_items, [1, 2, 3]);
});

test("manifest ordering and separators match the archived ASCII index", () => {
  assert.equal(manifest({ b: "2", a: "1" }), '{"a": "1", "b": "2"}');
});
