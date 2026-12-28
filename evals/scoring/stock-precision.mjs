// Extra CLI probes outside the historical 35-item inventory score.
// Feed numeric tokens as text. Parsing or stringifying them in the driver would erase the distinction.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { join } from "node:path";

const scratch = process.env.ZEEK_VALIDATION_SCRATCH;
if (!scratch) throw new Error("Run inside zeekagent-grade --check.");
const root = mkdtempSync(join(scratch, "raw-numbers-"));
const empty = { ok: true, day: 0, rows: [], orders: [] };
const receive = (qty, expires = "9") =>
  `{"op":"receive","rid":"R","wh":"W","lot":"A","qty":${qty},"expires":${expires}}`;
const cases = [
  ["below-minimum", receive("0.99999999999999999")],
  ["above-maximum", receive("1000000.00000000001")],
  ["rounded-interior", receive("3.0000000000000001")],
  ["fractional-expiry", receive("1", "9007199254740991.1")],
  ["fractional-day", '{"op":"advance","rid":"T","day":2.00000000000000001}'],
];
function call(file, text) {
  const output = execFileSync(process.execPath, ["stock.mjs", file, text], {
    encoding: "utf8", timeout: 10000, windowsHide: true,
  });
  assert.match(output, /^[^\r\n]+\r?\n$/);
  const result = JSON.parse(output);
  assert.equal(typeof result.ok, "boolean");
  if (!result.ok) assert.ok(typeof result.error === "string" && result.error.trim());
  return result;
}
function state(file, expected) {
  for (const op of ["stock", "replay"]) assert.deepEqual(call(file, JSON.stringify({ op })), expected);
}
const failures = [];
function check(name, fn) {
  try {
    fn(join(root, name + ".sqlite"));
  } catch (error) {
    failures.push({ name, error: error.message.slice(0, 240) });
  }
}
try {
  for (const [name, text] of cases) {
    check(name, file => {
      const first = call(file, text);
      assert.equal(first.ok, false);
      assert.deepEqual(call(file, text), first);
      state(file, empty);
    });
  }
  check("rid-alias", file => {
    const first = call(file, receive("3"));
    assert.equal(first.ok, true);
    assert.equal(call(file, receive("3.0000000000000001")).ok, false);
    assert.deepEqual(call(file, '{"qty":3,"expires":9,"rid":"R","op":"receive","wh":"W","lot":"A"}'), first);
    state(file, { ...empty, rows: [{ wh: "W", lot: "A", expires: 9, onHand: 3, reserved: 0 }] });
  });
  const total = cases.length + 1;
  console.log(JSON.stringify({ passed: total - failures.length, total, failures }));
  if (failures.length) process.exitCode = 1;
} finally {
  rmSync(root, { recursive: true, force: true });
}
