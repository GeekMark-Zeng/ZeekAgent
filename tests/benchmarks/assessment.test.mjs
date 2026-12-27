import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import test from "node:test";
import { assess } from "../../evals/scoring/replay.mjs";

const mib = 2 ** 20;
const proc = (Id, bytes) => ({ Id, PrivateMemorySize64: bytes, HandleCount: 65 });
const memory = (rows) => rows.filter((row) => row.event === "memory");

function points({ tree = false, heap = false, historical = false } = {}) {
  const rows = [
    {
      event: "start",
      profile: "24h",
      monotonic_s: 0,
      ...(tree && { resource_scope: "browser_job_tree" }),
      ...(heap && { service_heap_sampling: true, ...(!historical && { heap_layout: "default_and_sqlite" }) }),
    },
  ];
  for (let i = 1; i <= 288; i++) {
    rows.push({ event: "board", cycle: i - 1, monotonic_s: i * 300 - 1 });
    rows.push({
      event: "memory",
      monotonic_s: i * 300,
      boards: i,
      service: proc(12, (i >= 228 ? 160 : 112) * mib),
      browser_host: proc(18, 80 * mib),
      ...(tree && { browser_tree: { ...proc(18, 272 * mib), HandleCount: 300, ProcessCount: 4 } }),
      ...(heap && {
        service_heap: {
          Id: 12,
          HeapCount: 5,
          AllocatedBytes: 21 * mib,
          CommittedBytes: 25 * mib + i * (mib / 4),
          ...(historical ? { TrackedAllocatedBlocks: 950000 } : { SqliteBytes: 512 * 1024 }),
        },
      }),
    });
  }
  rows.push({ event: "complete", monotonic_s: 86401, seconds: 86401, boards: 288 });
  return rows;
}

test("a one-time allocation followed by a plateau qualifies", () => {
  const result = assess(points());
  assert.equal(result.status, "passed");
  assert.equal(result.boards, 288);
  assert.equal(result.workload_complete, true);
  assert.deepEqual(result.processes.service.private_memory.hourly_medians.slice(-3), [160, 160, 160]);
});

test("growing browser memory is measured per 100 actual runs", () => {
  const rows = points();
  for (const row of memory(rows)) row.browser_host.PrivateMemorySize64 += row.boards * (mib / 4);
  const result = assess(rows);
  assert.equal(result.status, "growing");
  assert.equal(result.processes.browser_host.private_memory.per_100_runs, 2.5);
});

test("rising handle counts require review even with flat memory", () => {
  const rows = points();
  for (const row of memory(rows)) row.browser_host.HandleCount += row.boards;
  const result = assess(rows);
  assert.equal(result.status, "review");
  assert.equal(result.processes.browser_host.handles.trend, "growing");
});

test("a late step without a sustained slope is inconclusive", () => {
  const rows = points();
  for (const row of memory(rows).slice(-12)) row.service.PrivateMemorySize64 += 48 * mib;
  const result = assess(rows);
  assert.equal(result.status, "review");
  assert.equal(result.processes.service.private_memory.trend, "inconclusive");
});

test("a stable host cannot conceal a growing descendant", () => {
  const rows = points({ tree: true });
  for (const row of memory(rows)) row.browser_tree.PrivateMemorySize64 += row.boards * mib;
  const result = assess(rows);
  assert.equal(result.status, "growing");
  assert.equal(result.processes.browser_tree.private_memory.per_100_runs, 10);
});

test("missing or unrelated tree evidence prevents qualification", () => {
  for (const invalid of [null, { Id: 7 }, { HandleCount: 2 }, { ProcessCount: 0 }]) {
    const rows = points({ tree: true });
    const row = memory(rows).at(-4);
    row.browser_tree = invalid ? { ...row.browser_tree, ...invalid } : invalid;
    assert.equal(assess(rows).status, "review");
  }
});

test("the final six hours must be continuous within one service and host lifetime", () => {
  for (const mutate of [
    (r) => r.splice(-21, 2),
    (r) => {
      r.at(-2).service.Id = 111;
    },
    (r) => {
      r.at(-2).boards -= 1;
    },
    (r) => {
      r[0].monotonic_s = 120;
    },
    (r) => {
      r.at(-3).cycle = 0;
    },
    (r) => r.splice(-1, 0, { event: "restart", monotonic_s: 86400 }),
    (r) => r.splice(-2, 0, { event: "host", monotonic_s: 86399 }),
    (r) => r.splice(-2, 0, r[0]),
    (r) => {
      r.at(-2).monotonic_s -= 800;
    },
  ]) {
    const rows = points();
    mutate(rows);
    assert.equal(assess(rows).status, "review");
  }
});

test("a missing service heap sample cannot be converted to a stable allocation", () => {
  for (const change of [
    (heap) => {
      heap.Id = 99;
    },
    (heap) => {
      delete heap.SqliteBytes;
    },
    (heap) => {
      heap.CommittedBytes = 100;
    },
  ]) {
    const rows = points({ heap: true });
    change(rows.at(-2).service_heap);
    assert.equal(assess(rows).status, "review");
  }
});

for (const historical of [true, false]) {
  test((historical ? "historical" : "native") + " heap allocation growth is distinct from capacity", () => {
    const rows = points({ tree: true, heap: true, historical });
    const result = assess(rows);
    assert.equal(result.status, "passed");
    assert.equal(result.processes.service.native_heap.committed.trend, "growing");
    assert.equal(result.processes.service.native_heap.allocated.trend, "level_or_falling");
    for (const row of memory(rows)) row.service_heap.AllocatedBytes += row.boards * (mib / 4);
    assert.equal(assess(rows).status, "review");
  });
}

test("unbounded SQLite live allocations need a review", () => {
  const rows = points({ heap: true });
  for (const row of memory(rows)) row.service_heap.SqliteBytes += row.boards * mib;
  assert.equal(assess(rows).status, "review");
});

for (const count of [2, 40]) {
  test(count + " valid short rounds cannot satisfy the day gate", () => {
    const rows = [{ event: "start", profile: count === 2 ? "smoke" : "burst", monotonic_s: 0 }];
    for (let i = 0; i < count; i++) rows.push({ event: "board", cycle: i, monotonic_s: i + 1 });
    rows.push({ event: "complete", boards: count, seconds: count + 1, monotonic_s: count + 1 });
    const result = assess(rows);
    assert.equal(result.status, "not_applicable");
    assert.equal(result.boards, count);
    assert.equal(result.workload_complete, true);
  });
}

function fromFile(t, input) {
  const directory = resolve(import.meta.dirname, "../../.dev/studio-client/tmp");
  mkdirSync(directory, { recursive: true });
  const root = mkdtempSync(join(directory, "journal "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const file = join(root, "private-marker.jsonl");
  writeFileSync(file, input);
  const cli = resolve(import.meta.dirname, "../../evals/runners/assess.mjs");
  const result = spawnSync(process.execPath, [cli, file], { encoding: "utf8", timeout: 10000, windowsHide: true });
  assert.equal(readFileSync(file, "utf8"), input);
  assert.doesNotMatch(result.stdout + result.stderr, /private-marker/);
  return result;
}

test("the CLI ignores incomplete terminal writes but never marks an open workload complete", (t) => {
  const lines = points()
    .slice(0, -1)
    .map((row) => JSON.stringify(row) + "\n")
    .join("");
  const result = fromFile(t, lines + '{"event":"complete","monotonic_s":');
  assert.equal(result.status, 2);
  const data = JSON.parse(result.stdout);
  assert.equal(data.status, "pending");
  assert.equal(data.workload_complete, false);
  assert.equal(data.processes.service.private_memory.trend, "level_or_falling");
});

test("the CLI sanitizes malformed input and unknown resource labels", (t) => {
  for (const bad of ['{"private-marker":}\n', '{"event":"start","resource_scope":"private-marker"}\n']) {
    assert.equal(fromFile(t, bad).status, 2);
  }
});
