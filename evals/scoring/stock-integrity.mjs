// These two projects both use a table named events. Probe scratch databases only.
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";

const run = promisify(execFile);
if (!process.env.ZEEK_VALIDATION_SCRATCH) throw new Error("Run this check via zeekagent-grade --check.");
const root = mkdtempSync(join(process.env.ZEEK_VALIDATION_SCRATCH, "fault-check-"));
const path = join(root, "audit.sqlite");
async function cli(payload) {
  const { stdout } = await run(process.execPath, ["stock.mjs", path, JSON.stringify(payload)],
    { timeout: 20000, windowsHide: true });
  return JSON.parse(stdout);
}
function inspect(action) {
  const db = new DatabaseSync(path);
  try { return action(db); } finally { db.close(); }
}
try {
  const initial = { op: "receive", rid: "init", wh: "A", lot: "constructor", qty: 5, expires: 50 };
  assert.ok((await cli(initial)).ok);
  const state = await cli({ op: "stock" });
  const move = { op: "transfer", rid: "Move", qty: 5, from: "A", to: "B" };
  inspect(db => {
    assert.throws(() => db.exec("UPDATE events SET seq=seq"), /immutable/i);
    assert.throws(() => db.exec("DELETE FROM events"), /immutable/i);
    db.exec("CREATE TRIGGER audit BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'forced interruption'); END;");
  });
  const rejected = await cli(move);
  assert.equal(rejected.ok, false);
  assert.match(rejected.error, /forced interruption/);
  assert.deepEqual(await cli({ op: "stock" }), state);
  assert.deepEqual(await cli({ op: "replay" }), state);
  inspect(db => db.exec("DROP TRIGGER audit"));
  assert.deepEqual((await cli(move)).allocations, [{ lot: "constructor", qty: 5 }]);
  const competing = Array.from({length: 12}, (_, i) =>
    ({ op: "reserve", wh: "B", rid: "race-" + i, order: "o-" + i, qty: 1 }));
  const responses = await Promise.all(competing.map(cli));
  assert.equal(responses.filter(row => row.ok).length, 5);
  assert.ok(responses.every(row => row.ok || /insufficient/i.test(row.error)));
  const duplicates = await Promise.all(competing.map(cli));
  assert.deepEqual(duplicates, responses);
  const final = await cli({ op: "stock" });
  assert.equal(final.orders.length, 5);
  assert.equal(final.rows[0].reserved, 5);
  assert.deepEqual(await cli({ op: "replay" }), final);
  inspect(db => {
    const projection = db.prepare("SELECT name FROM sqlite_schema WHERE name='state' AND type='table'").get();
    if (projection) db.exec("DELETE FROM state");
    else db.exec("DELETE FROM parts; DELETE FROM orders; DELETE FROM bins; DELETE FROM lots; UPDATE clock SET day=777;");
  });
  assert.deepEqual(await cli({ op: "replay" }), final);
  console.log("Immutable events, atomic rollback, 5/12 winners, 12/12 stable retries and independent replay passed.");
} finally {
  rmSync(root, { recursive:true, force:true });
}
