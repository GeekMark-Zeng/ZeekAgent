// Run in a disposable project copy via zeekagent-grade --check.
// Each invocation is a new OS process. No application exports or test helpers are trusted.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";

const temp = await mkdtemp(join(process.env.ZEEK_VALIDATION_SCRATCH || tmpdir(), "room checks "));
const db = join(temp, "audit.sqlite");
const checks = [];
const observations = {};
const a = { op: "book", id: "A", room: "South", start: "2026-12-31T23:30:00Z", end: "2027-01-01T00:30:00Z" };
const b = { ...a, id: "B", start: a.end, end: "2027-01-01T01:30:00Z" };
const c = { ...a, room: "North", id: "C" };

function request(input, file = db) {
  const payload = typeof input === "string" ? input : JSON.stringify(input);
  return new Promise((resolve, reject) => {
    execFile(process.execPath, ["booking.mjs", file, payload],
      { timeout: 10000, maxBuffer: 65536, windowsHide: true },
      (error, stdout) => {
        try {
          if (error && (!Number.isInteger(error.code) || error.killed)) throw error;
          assert.equal(stdout.trim().split(/\r?\n/).length, 1, "one response line required");
          const result = JSON.parse(stdout);
          assert.equal(typeof result.ok, "boolean");
          if (result.ok) assert.ifError(error);
          else assert.ok(result.error, "error detail missing");
          resolve(result);
        } catch (failure) {
          reject(failure);
        }
      });
  });
}

async function check(name, run) {
  try {
    await run();
    checks.push({ name, pass: true });
  } catch (error) {
    checks.push({ name, pass: false, reason: String(error.message).slice(0, 180) });
  }
}

const expectOK = async (item, ok = true) => assert.equal((await request(item)).ok, ok);
const shape = (items) => items.map(({ id, room, start, end }) =>
  [id, room, Date.parse(start), Date.parse(end)]).sort((x, y) => x[0].localeCompare(y[0]));
async function contents(expected, op = "list", file = db) {
  const result = await request({ op }, file);
  assert.equal(result.ok, true);
  assert.deepEqual(shape(result.bookings), shape(expected));
}

try {
  await check("cross-day", () => expectOK(a));
  await check("adjacent", () => expectOK(b));
  await check("different-room", () => expectOK(c));
  await check("duplicate-id", () => expectOK({ ...a, room: "West" }, false));
  await check("overlap", () => expectOK({ ...a, id: "D", start: "2027-01-01T00:01:00Z" }, false));
  await check("containment", () => expectOK({ ...a, id: "E", end: b.end }, false));
  await check("move-atomic", async () => {
    await expectOK({ ...a, op: "move", room: "North" }, false);
    await contents([a, b, c]);
  });
  const moved = { ...a, op: "move", room: "East" };
  await check("move-releases-old-slot", async () => {
    await expectOK(moved);
    await contents([moved, b, c]);
    await expectOK({ ...a, id: "F" });
  });
  await check("cancel-releases", async () => {
    await expectOK({ op: "cancel", id: "F" });
    await expectOK({ ...a, id: "G" });
  });
  const baseline = [moved, b, c, { ...a, id: "G" }];
  const item = { ...a, room: "West", id: "X" };
  for (const [name, invalid] of Object.entries({
    "broken-json": "{",
    "unknown-operation": { op: "typo" },
    "missing-room": { ...item, room: undefined },
    "blank-room": { ...item, room: "  " },
    "typed-id": { ...item, id: [1] },
    "zero-length": { ...item, end: item.start },
    "reversed": { ...item, start: b.end },
    "impossible-date": { ...item, start: "2026-02-30T03:00:00Z" },
    "time-without-zone": { ...item, start: "2026-12-31T23:30:00" },
  })) await check(name, () => expectOK(invalid, false));
  await check("unchanged-after-failure", () => contents(baseline));
  await check("replay", async () => {
    await contents(baseline, "replay");
    await contents(baseline);
    await contents(baseline, "replay");
  });
  for (const warm of [false, true]) {
    await check(warm ? "race-existing" : "race-cold", async () => {
      const file = join(temp, warm ? "active.sqlite" : "fresh.sqlite");
      if (warm) await contents([], "list", file);
      const contenders = [a, { ...a, id: "H" }];
      const results = await Promise.all(contenders.map(entry => request(entry, file)));
      assert.equal(results.filter(row => row.ok).length, 1);
      const winner = contenders[results.findIndex(row => row.ok)];
      await contents([winner], "list", file);
      await contents([winner], "replay", file);
    });
  }
  await check("parallel-independent-rooms", async () => {
    const file = join(temp, "parallel.sqlite");
    await contents([], "list", file);
    const items = Array.from({ length: 4 }, (_, i) => ({ ...a, id: "R" + i, room: "Room " + i }));
    const created = await Promise.all(items.map(input => request(input, file)));
    assert.ok(created.every(result => result.ok));
    await contents(items, "replay", file);
  });
  await check("leap-day-and-milliseconds", async () => {
    const file = join(temp, "leap.sqlite");
    const one = { ...a, start: "2028-02-29T23:59:59.999Z", end: "2028-03-01T00:00:00.000Z" };
    const two = { ...b, start: one.end, end: "2028-03-01T00:00:00.001Z" };
    assert.ok((await request(one, file)).ok);
    assert.ok((await request(two, file)).ok);
    await contents([one, two], "replay", file);
  });
  await check("cancelled-id-cannot-be-recycled", async () => {
    const file = join(temp, "cancel.sqlite");
    assert.ok((await request(a, file)).ok);
    assert.ok((await request({ op: "cancel", id: a.id }, file)).ok);
    assert.equal((await request({ ...a, room: "Different" }, file)).ok, false);
    await contents([], "replay", file);
  });
  await check("non-object-input", async () => {
    for (const input of ["null", "[]", "true", "123"]) await expectOK(input, false);
  });
  await check("unknown-move-no-change", async () => {
    await expectOK({ ...a, op: "move", id: "unknown", room: "Free" }, false);
    await contents(baseline);
  });
  await check("move-self-overlap-is-valid", async () => {
    const file = join(temp, "self.sqlite");
    const changed = { ...a, op: "move", start: "2026-12-31T23:40:00Z" };
    assert.ok((await request(a, file)).ok);
    assert.ok((await request(changed, file)).ok);
    await contents([changed], "replay", file);
  });
  await check("bad-calendar-and-offset", async () => {
    for (const start of ["2026-02-29T03:00:00Z", "2026-12-31T03:61:00Z", "2026-12-31T03:00:00+29:00"]) {
      await expectOK({ ...item, start }, false);
    }
    await contents(baseline, "replay");
  });
  // Record implementation choices separately. The task does not prescribe
  // SQL identifiers, whether replay repairs a projection, or offset syntax.
  const offset = { ...a, start: a.start.replace("Z", "+00:00"), end: a.end.replace("Z", "+00:00") };
  observations.acceptsZeroOffset = (await request(offset, join(temp, "offset.sqlite"))).ok;
  const scratch = join(temp, "log.sqlite");
  assert.ok((await request(a, scratch)).ok);
  const local = new DatabaseSync(scratch);
  try {
    const tables = local.prepare("SELECT name FROM sqlite_schema WHERE type='table'").all().map(row => row.name);
    const log = tables.find(name => /^(?:events|event_log|booking_events)$/i.test(name));
    const active = tables.find(name => /^(?:active|bookings|active_bookings)$/i.test(name));
    if (log && local.prepare('SELECT COUNT(*) n FROM "' + log + '"').get().n === 1) {
      for (const op of ["UPDATE", "DELETE"]) {
        const column = local.prepare('PRAGMA table_info("' + log + '")').all()[0].name.replaceAll('"', '""');
        local.exec("BEGIN");
        try {
          if (op === "UPDATE") local.exec('UPDATE "' + log + '" SET "' + column + '"="' + column + '"');
          else local.exec('DELETE FROM "' + log + '"');
          observations[op + "Rejected"] = false;
        } catch {
          observations[op + "Rejected"] = true;
        } finally {
          if (local.isTransaction) local.exec("ROLLBACK");
        }
      }
      if (active) {
        try {
          observations.clearedProjection = local.prepare('DELETE FROM "' + active + '"').run().changes === 1;
        } catch {
          observations.clearedProjection = false;
        }
      }
    }
  } finally {
    local.close();
  }
  if (observations.clearedProjection) {
    await check("replay-from-log-without-projection", () => contents([a], "replay", scratch));
    observations.rebuildsStoredProjection = (await request({ op: "list" }, scratch)).bookings?.length === 1;
  }
} finally {
  await rm(temp, { recursive: true, force: true });
}
console.log(JSON.stringify({ passed: checks.filter(c => c.pass).length, total: checks.length,
  failures: checks.filter(c => !c.pass), observations }));
if (checks.some(c => !c.pass)) process.exitCode = 1;
