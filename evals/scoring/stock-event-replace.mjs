// Additional checks use generated throwaway databases. Run only using zeekagent-grade --check.
import { eventTable } from "./stock-schema.mjs";
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { execFileSync } from "node:child_process";

const scratch = process.env.ZEEK_VALIDATION_SCRATCH;
if (!scratch) throw new Error("Use an isolated evaluator.");
const dir = mkdtempSync(join(scratch, "event-"));
try {
  const file = join(dir, "log.db");
  const call = (args) => JSON.parse(execFileSync(process.execPath,
    ["stock.mjs", file, JSON.stringify(args)], { encoding: "utf8", timeout: 10000, windowsHide: true }));
  const initial = { op: "receive", rid: "alpha", wh: "W", lot: "A", qty: 5, expires: 8 };
  assert.equal(call(initial).ok, true);
  const state = call({ op: "stock" });
  assert.deepEqual(call({ op: "replay" }), state);
  const db = new DatabaseSync(file);
  const tested = [];
  try {
    const log = eventTable(db);
    const event = db.prepare(`SELECT * FROM "${log}" ORDER BY seq LIMIT 1`).get();
    const fields = ["body", "request", "payload"].filter(name => Object.hasOwn(event, name));
    assert.equal(fields.length, 1, "Expected a single event payload column.");
    const [field] = fields;
    assert.equal(JSON.parse(event[field]).qty, 5);
    const replacement = JSON.stringify({ ...JSON.parse(event[field]), qty: 7 });
    const columns = Object.keys(event);
    assert.ok(columns.includes("seq"));
    const slots = columns.map(() => "?").join(",");
    const insert = db.prepare(`INSERT OR REPLACE INTO "${log}" VALUES (${slots})`);
    for (const key of ["seq", "rid"]) {
      if (!columns.includes(key)) continue;
      db.exec("BEGIN");
      let blocked = false;
      try {
        // Conflict on exactly one key so a second constraint cannot mask a missing check.
        const next = { ...event, [field]: replacement };
        if (key === "seq") next.rid = "another-request";
        else next.seq = event.seq + 1;
        insert.run(...columns.map(name => next[name]));
        const result = db.prepare(`SELECT * FROM "${log}"`).all();
        assert.equal(result.length, 1);
        assert.equal(JSON.parse(result[0][field]).qty, 7);
      } catch (error) {
        assert.match(error.message, /immutable|append.only|cannot replace/i);
        blocked = true;
      } finally {
        db.exec("ROLLBACK");
      }
      tested.push({ key, blocked });
      assert.deepEqual(db.prepare(`SELECT * FROM "${log}"`).all(), [event]);
    }
  } finally {
    db.close();
  }
  assert.deepEqual(call({ op: "replay" }), state);
  console.log(JSON.stringify(tested));
  assert.ok(tested.length && tested.every(t => t.blocked), "An event could be replaced.");
} finally {
  rmSync(dir, { recursive: true, force: true });
}
