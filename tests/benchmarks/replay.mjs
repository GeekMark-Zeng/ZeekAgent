import assert from "node:assert/strict";
import { closeSync, openSync, writeFileSync } from "node:fs";
import { setTimeout as wait } from "node:timers/promises";

import { assessFile } from "../../evals/runners/assess.mjs";
import { rounded } from "./measurements.mjs";

const hostClock = { now: () => performance.now(), wait };

function observations(info) {
  const counters = [
    "cycle",
    "seconds",
    "peak_seats",
    "peak_first_model_requests",
    "accept_ms",
    "rate_limits",
    "events",
    "db_bytes",
    "wal_bytes",
  ];
  const data = Object.fromEntries(counters.filter((key) => Number.isFinite(info[key])).map((key) => [key, info[key]]));
  if (Array.isArray(info.control_ms) && info.control_ms.every(Number.isFinite)) data.control_ms = info.control_ms;
  return data;
}

export function processSnapshot(frame, service, browser, detailed) {
  if (frame === "unstable") return null;
  const [type, ...fields] = frame.split(" ");
  assert.equal(type, "sample");
  assert.equal(fields.length, 16);
  const data = fields.map(Number);
  assert.ok(data.every((n) => Number.isSafeInteger(n) && n >= 0));
  assert.equal(data[11], browser);
  assert.ok(service > 0 && browser > 0 && service !== browser);
  const mib = (i) => rounded(data[i] / 2 ** 20);
  const counters = (i) => ({ WorkingSetSize: mib(i), PagefileUsage: mib(i + 1) });
  const point = {
    service: { ...counters(0), PeakWorkingSetSize: mib(2), PeakPagefileUsage: mib(3) },
    driver: counters(4),
    browser: counters(6),
    threads: data[8],
    handles: data[9],
    pool_kib: Math.floor(data[10] / 1024),
  };
  if (detailed) {
    assert.ok(data[1] > 0 && data[9] > 0 && data[12] > 0 && data[13] > 0 && data[15] > 0);
    assert.ok(data[7] >= data[12] && data[14] >= data[13]);
    point.tree = {
      service: { Id: service, PrivateMemorySize64: data[1], HandleCount: data[9] },
      browser_host: { Id: browser, PrivateMemorySize64: data[12], HandleCount: data[13] },
      browser_tree: { Id: browser, PrivateMemorySize64: data[7], HandleCount: data[14], ProcessCount: data[15] },
    };
  }
  return point;
}

export async function readProcessSnapshot(host, service, detailed = false, clock = hostClock) {
  const deadline = clock.now() + 3000;
  while (true) {
    const remaining = Math.floor(deadline - clock.now());
    assert.ok(remaining > 0, "The paired browser membership did not stabilize");
    host.send([service, process.pid, Number(detailed)].join(" "));
    const point = processSnapshot(await host.receive(remaining), service, host.browserPid, detailed);
    // Either membership query can race renderer exit. Never extend the deadline
    // or supply a partial tree for a required reading, even without handle counts.
    if (point) return point;
    await clock.wait(Math.min(15, Math.max(0, deadline - clock.now())));
  }
}

export class Replay {
  constructor(profile, write, clock = hostClock) {
    assert.ok(["smoke", "burst", "24h"].includes(profile));
    this.profile = profile;
    this.clock = clock;
    this.write = write;
    this.boards = 0;
    this.next = 0;
    this.start = clock.now();
    this.mark("start", {
      profile,
      resource_scope: "browser_job_tree",
      service_heap_sampling: true,
      heap_layout: "default_and_sqlite",
    });
  }

  mark(event, payload = {}) {
    this.write({ ...payload, event, monotonic_s: Math.round(this.clock.now() - this.start) / 1000 });
  }

  async phase(phase, run, checkIdle) {
    assert.equal(phase, this.next);
    assert.ok(phase === 0 || phase === 1);
    const long = this.profile === "24h";
    const until = this.start + (phase ? 24 : 6) * 3_600_000;
    const count = (phase + 1) * (this.profile === "burst" ? 20 : 1);
    this.mark(phase ? "restart" : "host", { phase, boards: this.boards });
    while (true) {
      const begin = this.clock.now();
      const { info, sample } = await run(this.boards);
      assert.equal(info.cycle, this.boards);
      this.mark("board", observations(info));
      const { heap, sqlite_bytes } = sample.memory;
      this.mark("memory", {
        boards: ++this.boards,
        ...sample.tree,
        service_heap: {
          Id: sample.tree.service.Id,
          HeapCount: heap.process_heap_count,
          AllocatedBytes: heap.default_allocated,
          CommittedBytes: heap.default_committed,
          SqliteBytes: sqlite_bytes,
        },
      });
      if (!long) {
        if (this.boards === count) break;
        continue;
      }
      if (this.boards === 1) {
        for (let minute = 1; minute <= 10; minute++) {
          await this.clock.wait(60_000);
          checkIdle();
          this.mark("idle", { seconds: 60 * minute, new_model_requests: 0 });
        }
      }
      if (this.clock.now() >= until) break;
      await this.clock.wait(Math.max(0, Math.min(until, begin + 300_000) - this.clock.now()));
    }
    this.next++;
  }

  finish() {
    assert.equal(this.next, 2);
    const seconds = (this.clock.now() - this.start) / 1000;
    if (this.profile === "24h") assert.ok(seconds >= 86400 && this.boards >= 240);
    this.mark("complete", { boards: this.boards, seconds });
    this.next++;
  }
}

// The scratch profile is discarded; its adjacent measurement file contains only process counters and durations.
export async function recorded(root, profile, run) {
  const path = root + "-replay.jsonl";
  const fd = openSync(path, "wx", 0o600);
  console.log("Replay journal:", path);
  let result;
  try {
    const replay = new Replay(profile, (row) => writeFileSync(fd, JSON.stringify(row) + "\n"));
    result = await run(replay);
    replay.finish();
  } finally {
    closeSync(fd);
  }
  const assessment = assessFile(path);
  assert.equal(assessment.workload_complete, true);
  assert.equal(assessment.status, profile === "24h" ? "passed" : "not_applicable", assessment.reason);
  return { ...result, assessment };
}
