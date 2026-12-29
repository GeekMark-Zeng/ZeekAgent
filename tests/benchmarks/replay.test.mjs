import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { join, resolve } from "node:path";
import test from "node:test";
import { assess } from "../../evals/scoring/replay.mjs";
import { Replay, processSnapshot, readProcessSnapshot, recorded } from "./replay.mjs";

const frame = "sample 400 300 500 400 12 15 770 520 5 80 4000 22 250 130 240 4";
const memory = {
  heap: { process_heap_count: 3, default_allocated: 110, default_committed: 250 },
  sqlite_bytes: 52,
};

test("the drained frame binds the service and all descendants to the launched host", () => {
  const point = processSnapshot(frame, 12, 22, true);
  assert.deepEqual(point.tree, {
    service: { Id: 12, PrivateMemorySize64: 300, HandleCount: 80 },
    browser_host: { Id: 22, PrivateMemorySize64: 250, HandleCount: 130 },
    browser_tree: { Id: 22, PrivateMemorySize64: 520, HandleCount: 240, ProcessCount: 4 },
  });
});

test("ownership and handle count mismatches do not supply resource evidence", () => {
  assert.throws(() => processSnapshot(frame, 12, 18, true));
  assert.throws(() => processSnapshot(frame.replace("240 4", "120 4"), 12, 22, true));
  assert.throws(() => processSnapshot(frame.replace("250 130", "530 130"), 12, 22, true));
  assert.equal(processSnapshot("unstable", 12, 22, true), null);
});

test("the ordinary end-of-run memory reading waits for a complete tree within its original deadline", async () => {
  const remaining = [];
  const host = {
    browserPid: 22,
    send: (line) => assert.equal(line, `12 ${process.pid} 0`),
    receive: (ms) => remaining.push(ms) === 1 ? "unstable" : frame,
  };
  let now = 0;
  const point = await readProcessSnapshot(host, 12, false, { now: () => now, wait: (ms) => { now += ms; } });
  assert.deepEqual(point, processSnapshot(frame, 12, 22, false));
  assert.deepEqual(remaining, [3000, 2985]);
});

test("an incomplete tree never becomes an idle reading by extending the deadline", async () => {
  let now = 0;
  const host = { browserPid: 22, send() {}, receive: () => "unstable" };
  const clock = { now: () => now, wait: (ms) => { now += ms; } };
  await assert.rejects(readProcessSnapshot(host, 12, false, clock), /did not stabilize/);
  assert.equal(now, 3000);
});

function simulated(profile, durationMs = 8_000) {
  const rows = [];
  let now = 0;
  const clock = {
    now: () => now,
    wait: async (ms) => {
      now += ms;
    },
  };
  const replay = new Replay(profile, (row) => rows.push(row), clock);
  const execute = async (cycle) => {
    now += durationMs;
    return {
      info: { cycle, seconds: durationMs / 1000 },
      sample: { memory, tree: processSnapshot(frame, 12, 22, true).tree },
    };
  };
  return { rows, replay, execute };
}

test("the controlled clock preserves a ten-minute initial idle, a six-hour restart and a full day", async () => {
  const { replay, rows, execute } = simulated("24h");
  let checked = 0;
  await replay.phase(0, execute, () => checked++);
  const restart = replay.boards;
  assert.equal(checked, 10);
  assert.ok(restart >= 71 && restart <= 73);
  assert.ok(rows.at(-1).monotonic_s >= 21600);
  await replay.phase(1, execute, () => checked++);
  replay.finish();
  const result = assess(rows);
  assert.ok(result.elapsed_hours >= 24);
  assert.ok(replay.boards >= 287 && replay.boards <= 290);
  assert.equal(result.status, "passed");
});

test("a surprise request in an idle window stops the replay before completion", async () => {
  const { rows, replay, execute } = simulated("24h");
  await assert.rejects(
    replay.phase(0, execute, () => assert.fail("request")),
    /request/,
  );
  assert.equal(
    rows.some((row) => row.event === "complete"),
    false,
  );
});

test("a failed phase cannot produce a terminal summary", async () => {
  const { replay, rows } = simulated("burst");
  await assert.rejects(
    replay.phase(0, async () => assert.fail("lost board")),
    /lost board/,
  );
  assert.throws(() => replay.finish());
  assert.equal(assess(rows).workload_complete, false);
});

test("the journal survives profile cleanup, stays read-only to later launches and holds no task content", async (t) => {
  const directory = resolve(import.meta.dirname, "../../.dev/studio-client/tmp");
  mkdirSync(directory, { recursive: true });
  const root = mkdtempSync(join(directory, "isolated sample "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const runRoot = join(root, "scratch");
  mkdirSync(runRoot);
  const { execute } = simulated("smoke");
  const session = async (replay) => {
    const controlled = async (cycle) => {
      const result = await execute(cycle);
      result.info.task = "not-for-export";
      return result;
    };
    await replay.phase(0, controlled);
    await replay.phase(1, controlled);
    return { verified: 20 };
  };
  const summary = await recorded(runRoot, "smoke", session);
  assert.equal(summary.assessment.workload_complete, true);
  assert.equal(summary.verified, 20);
  rmSync(runRoot, { recursive: true });
  const location = runRoot + "-replay.jsonl";
  const text = readFileSync(location, "utf8");
  assert.doesNotMatch(text, /not-for-export/);
  await assert.rejects(recorded(runRoot, "smoke", session), { code: "EEXIST" });
  assert.equal(readFileSync(location, "utf8"), text);
});

for (const [profile, count] of [
  ["smoke", 2],
  ["burst", 40],
]) {
  test(profile + " has one restart and the original board count", async () => {
    const { replay, rows, execute } = simulated(profile);
    await replay.phase(0, execute);
    assert.equal(replay.boards, count / 2);
    await replay.phase(1, execute);
    replay.finish();
    assert.equal(replay.boards, count);
    assert.equal(rows.filter((row) => row.event === "restart").length, 1);
    const result = assess(rows);
    assert.equal(result.workload_complete, true);
    assert.equal(result.status, "not_applicable");
  });
}
