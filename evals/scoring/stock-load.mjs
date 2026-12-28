// Stage alongside an inventory implementation and run via zeekagent-grade --check.
// Every repetition opens a new disk database. The measured interval contains only requests.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";

function workload() {
  const records = [];
  let random = 0x159d;
  const next = n => ((random = (Math.imul(random, 1664525) + 1013904223) >>> 0) % n);
  const add = (request, ok = true) => records.push([{ rid: "Q-" + records.length, ...request }, ok]);
  const warehouses = ["A", "B", "C"];
  for (let day = 1; day <= 100; day++) {
    const lot = "Lot-" + day;
    add({ op: "receive", wh: "A", lot, qty: 100, expires: day });
    add({ op: "transfer", from: "A", to: "B", qty: 35 });
    add({ op: "transfer", from: "A", to: "C", qty: 30 });
    add({ op: "receive", wh: "B", lot, qty: 10, expires: day + 1 }, false);
    add({ op: "reserve", wh: "A", order: "TooMany-" + day, qty: 36 }, false);
    for (let i = 0; i < 10; i++) {
      const w = next(3);
      const wh = warehouses[w];
      const to = warehouses[(w + 1 + next(2)) % 3];
      const order = "Ord-" + day + "-" + i;
      const hold = { op: "reserve", wh, order: "H-" + order, qty: 1 };
      add({ op: "reserve", wh, order, qty: 1 + next(2) });
      add({ op: "ship", order });
      add({ op: "ship", order }, false);
      add(hold);
      add({ op: "release", order: hold.order });
      add(hold, false);
      add({ op: "transfer", from: wh, to, qty: 1 });
      add({ op: "transfer", from: to, to: wh, qty: 1 });
      add({ op: "transfer", from: wh, to: wh, qty: 1 }, false);
    }
    add({ op: "reserve", wh: "B", order: "Expire-" + day, qty: 1 });
    add({ op: "release", order: "Missing-" + day }, false);
    add({ op: "advance", day });
    add({ op: "ship", order: "Expire-" + day }, false);
    add({ op: "advance", day }, false);
  }
  return records;
}

async function sample(file) {
  const submitted = await import("./stock.mjs");
  const input = workload();
  const open = submitted.open ?? submitted.connect ?? submitted.openStock;
  const storage = open ? open(file) : new submitted.Stock(file);
  assert.equal(typeof storage.close, "function");
  try {
    const method = storage.request ?? storage.execute;
    assert.equal(typeof method, "function");
    const request = method.bind(storage);
    const start = performance.now();
    const results = input.map(([payload]) => request(payload));
    const elapsed = performance.now() - start;
    for (const [index, result] of results.entries()) {
      assert.equal(result.ok, input[index][1], "Unexpected response " + index + " " + JSON.stringify(result));
      if (!result.ok) assert.ok(typeof result.error === "string" && result.error.length);
    }
    const expected = { ok: true, day: 100, rows: [], orders: [] };
    for (const op of ["stock", "replay"]) assert.deepEqual(request({ op }), expected);
    const accepted = results.filter(r => r.ok).length;
    console.log(JSON.stringify({ count: results.length, accepted, ms: elapsed, rate: results.length * 1000 / elapsed }));
  } finally {
    storage.close();
  }
}

if (!process.env.ZEEK_VALIDATION_SCRATCH) throw new Error("Run this check via zeekagent-grade --check.");
if (process.argv[2] === "--worker") {
  await sample(process.argv[3]);
} else {
  const scratch = mkdtempSync(join(process.env.ZEEK_VALIDATION_SCRATCH, "stock load "));
  try {
    const child = spawnSync(process.execPath, [import.meta.filename, "--worker", join(scratch, "case.sqlite")], {
      windowsHide: true, encoding: "utf8", timeout: 240000, maxBuffer: 65536,
    });
    assert.equal(child.status, 0, child.error?.message ?? child.stderr.slice(0, 500));
    const result = JSON.parse(child.stdout);
    assert.equal(result.count, 10000);
    assert.equal(result.accepted, 6500);
    assert.ok(result.ms > 0 && result.rate > 0);
    console.log(JSON.stringify(result));
  } finally {
    rmSync(scratch, { recursive: true, force: true });
  }
}
