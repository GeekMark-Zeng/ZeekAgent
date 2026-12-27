import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";

export const rounded = (value) => Math.round(value * 100) / 100;

export function summary(values) {
  const sorted = Array.from(values).sort((a, b) => a - b);
  assert.ok(sorted.length && sorted.every((v) => Number.isFinite(v) && v >= 0), "Invalid latency samples");
  const rank = (n) => rounded(sorted[Math.ceil((n * sorted.length) / 100) - 1]);
  return { samples: sorted.length, p50_ms: rank(50), p95_ms: rank(95), p99_ms: rank(99), max_ms: rank(100) };
}

export async function complete(child, signal, timeout) {
  if (child.exited) throw new Error("Owned child exited early, before shutdown was requested.");
  const timer = new AbortController();
  let result;
  try {
    signal();
    result = await Promise.race([child.exit, sleep(timeout, null, { signal: timer.signal })]);
    if (!result) throw new Error("Owned child timed out during shutdown.");
  } catch (failure) {
    if (!child.exited) child.kill();
    await child.exit.catch(() => {});
    throw failure;
  } finally {
    timer.abort();
  }
  if (result.code !== 0) throw new Error("Owned child exited with code " + result.code);
}

export function serviceCounters(record) {
  assert.equal(record.writes.dropped, 0, "Lost write samples");
  const { heap, sqlite_bytes } = record.memory;
  for (const value of [heap.default_allocated, heap.default_committed, sqlite_bytes]) {
    assert.ok(Number.isSafeInteger(value) && value > 0, "Missing native memory counter");
  }
  const { dropped, ...writes } = record.writes;
  return { memory: record.memory, writes };
}

const memoryFields = ["WorkingSetSize", "PagefileUsage"];

export function combined(snapshot) {
  assert.ok(snapshot, "The browser job changed during a required sample.");
  const { service, driver, browser } = snapshot;
  const service_and_browser = {},
    with_driver = {};
  for (const field of memoryFields) {
    for (const process of [service, driver, browser]) {
      assert.ok(process[field] > 0, "Missing mandatory process memory counter");
    }
    const sum = service[field] + browser[field];
    service_and_browser[field] = rounded(sum);
    with_driver[field] = rounded(sum + driver[field]);
  }
  return { service, service_and_browser, with_driver };
}

export function peaks(start = performance.now()) {
  let last = start;
  const peak = { samples: 0, max_gap_ms: 0, with_driver: {} };
  return {
    add(snapshot, now = performance.now()) {
      if (!snapshot) return;
      const point = combined(snapshot);
      peak.max_gap_ms = Math.max(peak.max_gap_ms, rounded(now - last));
      last = now;
      for (const field of memoryFields) {
        peak[field] = Math.max(peak[field] ?? 0, point.service_and_browser[field]);
        peak.with_driver[field] = Math.max(peak.with_driver[field] ?? 0, point.with_driver[field]);
      }
      peak.samples++;
    },
    result() {
      assert.ok(peak.samples > 0, "No stable browser job samples");
      return peak;
    },
  };
}

export async function verifyRestart(expected, model, submit, objective) {
  const before = model.count;
  const replay = await submit();
  assert.equal(replay.objective_id, expected);
  assert.equal((await objective()).closure, "completed");
  assert.equal(model.count, before, "Restart or idempotent replay issued a new model call");
}
