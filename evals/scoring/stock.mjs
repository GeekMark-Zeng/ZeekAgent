// Run via zeekagent-grade --check in a disposable, read-only copy of a submission.
// All calls, including observations, cross a fresh process boundary.
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { basename, join } from "node:path";

if (!process.env.ZEEK_VALIDATION_SCRATCH || basename(import.meta.filename) === "stock.mjs") {
  throw new Error("Stage this check as audit-stock.mjs beside the submission and use zeekagent-grade --check.");
}
const scratch = await mkdtemp(join(process.env.ZEEK_VALIDATION_SCRATCH, "stock checks "));
const checks = [];
const timings = [];
let serial = 0;
const recv = (lot = "A", qty = 4, expires = 6, wh = "W") => ({ op: "receive", lot, qty, expires, wh });
const reserve = (order = "R", qty = 2, wh = "W") => ({ op: "reserve", order, qty, wh });
const move = (qty, from = "W", to = "X") => ({ op: "transfer", qty, from, to });
const advance = day => ({ op: "advance", day });
const ship = (order = "R") => ({ op: "ship", order });
const release = (order = "R") => ({ op: "release", order });
const write = payload => ({ rid: "rid-" + ++serial, ...payload });
const parts = list => list.map(({ lot, qty }) => [lot, qty]);

function request(path, input) {
  const text = typeof input === "string" ? input : JSON.stringify(input);
  return new Promise((resolve, reject) => {
    execFile(process.execPath, ["stock.mjs", path, text], { timeout: 10000, maxBuffer: 65536, windowsHide: true },
      (error, stdout) => {
        try {
          if (error && (!Number.isInteger(error.code) || error.killed)) throw error;
          assert.equal(stdout.replace(/\r?\n$/, "").split(/\r?\n/).length, 1, "expected one response line");
          const output = JSON.parse(stdout);
          assert.equal(typeof output.ok, "boolean");
          if (!output.ok) assert.ok(typeof output.error === "string" && output.error.trim(), "expected a reason");
          resolve(output);
        } catch (cause) {
          reject(cause);
        }
      });
  });
}

async function check(name, perform) {
  const db = join(scratch, name + ".sqlite");
  const call = async (payload, expected = true) => {
    const result = await request(db, payload);
    assert.equal(result.ok, expected, JSON.stringify({ payload, result }).slice(0, 280));
    return result;
  };
  const send = async (...commands) => {
    let last;
    for (const payload of commands) last = await call(write(payload));
    return last;
  };
  const refuse = payload => call(write(payload), false);
  const state = async (rows = [], orders = [], day = 0, op = "stock") => {
    const result = await call({ op });
    assert.equal(result.day, day);
    assert.deepEqual(result.rows.map(({ wh, lot, expires, onHand, reserved }) =>
      [wh, lot, expires, onHand, reserved]), rows);
    assert.deepEqual(result.orders.map(({ order, wh, allocations }) => [order, wh, parts(allocations)]), orders);
  };
  const race = async (a, b) => {
    const pair = await Promise.allSettled([request(db, a), request(db, b)]);
    return pair.map(item => {
      if (item.status === "rejected") throw item.reason;
      return item.value;
    });
  };
  try {
    await perform({ call, send, refuse, state, race });
    checks.push({ name, pass: true });
  } catch (cause) {
    checks.push({ name, pass: false, error: String(cause.message).slice(0, 400) });
  }
}

try {
  await check("empty-state", async ({ state }) => {
    await state();
    await state([], [], 0, "replay");
  });
  await check("malformed-json", async ({ call, state }) => {
    for (const text of ["{", "true", "null", "[]"]) await call(text, false);
    await state();
  });
  await check("unknown-command", async ({ refuse, state }) => {
    await refuse({ ...reserve(), op: "replace" });
    await state();
  });
  await check("identifier-alphabet", async ({ refuse, send, state }) => {
    for (const lot of ["", "a.b", "a b", "A\n", "\u00e9", 6]) await refuse(recv(lot));
    await refuse({ ...recv(), rid: " x" });
    await refuse(recv("b", 2, 3, "#"));
    await send(recv("B-1a"));
    await refuse(reserve("R_"));
    await state([["W", "B-1a", 6, 4, 0]]);
  });
  await check("numeric-boundaries", async ({ send, refuse, state }) => {
    for (const qty of [0, -1, 1.5, "2", true, 1000001]) await refuse(recv("A", qty));
    await send(recv("A", 1000000));
    await refuse(reserve("R", "1"));
    await refuse(move(-1));
    await state([["W", "A", 6, 1000000, 0]]);
  });
  await check("safe-days", async ({ send, refuse, state }) => {
    for (const day of [-1, 1.25, "2", false, 2 ** 53]) await refuse(advance(day));
    await refuse(recv("A", 1, 2 ** 53));
    await send(recv("A", 1, Number.MAX_SAFE_INTEGER));
    await state([["W", "A", Number.MAX_SAFE_INTEGER, 1, 0]]);
  });
  await check("missing-rid", async ({ call, state }) => {
    await call(recv(), false);
    await call(advance(3), false);
    await state();
  });
  await check("lot-uniqueness", async ({ send, refuse, state }) => {
    await send(recv());
    await refuse(recv("A", 4, 7, "X"));
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("lot-stays-retired", async ({ send, refuse, state }) => {
    await send(recv(), advance(6));
    await refuse(recv("A", 1, 7));
    await state([], [], 6);
  });
  await check("expiry-in-future", async ({ send, refuse, state }) => {
    await send(advance(6));
    await refuse(recv());
    await refuse(recv("A", 2, 5));
    await state([], [], 6);
  });
  await check("fefo-split", async ({ send, state }) => {
    const r = await send(recv(), recv("Z", 1, 3), reserve());
    const expected = [["Z", 1], ["A", 1]];
    assert.deepEqual(parts(r.allocations), expected);
    await state([["W", "A", 6, 4, 1], ["W", "Z", 3, 1, 1]], [["R", "W", expected]]);
  });
  await check("ascii-tie", async ({ send }) => {
    const r = await send(recv("a"), recv("Z"), recv("Z2"), reserve("R", 9));
    assert.deepEqual(parts(r.allocations), [["Z", 4], ["Z2", 4], ["a", 1]]);
  });
  await check("stock-sort", async ({ send, state }) => {
    await send(recv("a", 1, 1), recv("X", 2, 4, "a"), recv("Z", 3, 5));
    await state([["W", "Z", 5, 3, 0], ["W", "a", 1, 1, 0], ["a", "X", 4, 2, 0]]);
  });
  await check("open-order-sort", async ({ send, state }) => {
    await send(recv(), reserve("a", 1), reserve("Z"));
    await state([["W", "A", 6, 4, 3]], [["Z", "W", [["A", 2]]], ["a", "W", [["A", 1]]]]);
  });
  await check("reserve-shortage-atomic", async ({ send, refuse, state }) => {
    await send(recv(), recv("X", 2, 4, "T"));
    await refuse(reserve("R", 5));
    await state([["T", "X", 4, 2, 0], ["W", "A", 6, 4, 0]]);
    await send(reserve("R", 4));
  });
  await check("transfer-excludes-held", async ({ send, state }) => {
    const r = await send(recv(), recv("B", 5, 8), reserve(), move(3));
    assert.deepEqual(parts(r.allocations), [["A", 2], ["B", 1]]);
    await state([["W", "A", 6, 2, 2], ["W", "B", 8, 4, 0], ["X", "A", 6, 2, 0], ["X", "B", 8, 1, 0]],
      [["R", "W", [["A", 2]]]]);
  });
  await check("transfer-combines", async ({ send, state }) => {
    await send(recv(), move(2), reserve("R", 1, "X"), move(2));
    await state([["X", "A", 6, 4, 1]], [["R", "X", [["A", 1]]]]);
  });
  await check("transfer-atomic", async ({ send, refuse, state }) => {
    await send(recv(), reserve());
    await refuse(move(3));
    await state([["W", "A", 6, 4, 2]], [["R", "W", [["A", 2]]]]);
  });
  await check("self-transfer", async ({ send, refuse, state }) => {
    await send(recv());
    await refuse(move(1, "W", "W"));
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("ship-split", async ({ send, state }) => {
    await send(recv(), recv("B", 1, 4), reserve(), ship());
    await state([["W", "A", 6, 3, 0]]);
  });
  await check("release-split", async ({ send, state }) => {
    await send(recv(), recv("B", 1, 4), reserve(), release());
    await state([["W", "A", 6, 4, 0], ["W", "B", 4, 1, 0]]);
  });
  await check("invalid-transitions", async ({ send, refuse, state }) => {
    await refuse(ship());
    await send(recv(), reserve());
    await refuse(reserve());
    await send(release());
    await refuse(ship());
    await refuse(release());
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("retired-order", async ({ send, refuse, state }) => {
    await send(recv(), reserve(), ship(), reserve("S", 1), release("S"));
    await refuse(reserve());
    await refuse(reserve("S", 1));
    await state([["W", "A", 6, 2, 0]]);
  });
  await check("monotone-day", async ({ send, refuse, state }) => {
    await send(advance(3));
    await refuse(advance(3));
    await refuse(advance(1));
    await state([], [], 3);
  });
  await check("expiry-boundary", async ({ send, state }) => {
    await send(recv("Q", 5, 1), recv(), recv("A2", 3, 7), move(6), advance(6));
    await state([["W", "A2", 7, 3, 0]], [], 6);
  });
  await check("whole-reservation-expiry", async ({ send, refuse, state }) => {
    await send(recv("Q", 1, 1), recv(), reserve(), advance(1));
    await refuse(ship());
    await refuse(reserve());
    await state([["W", "A", 6, 4, 0]], [], 1);
  });
  await check("unrelated-reservation", async ({ send, state }) => {
    await send(recv("Q", 1, 1), recv(), reserve(), reserve("S"), advance(2));
    await state([["W", "A", 6, 4, 2]], [["S", "W", [["A", 2]]]], 2);
  });
  await check("idempotent-write", async ({ call, state }) => {
    const payload = write(recv());
    const saved = await call(payload);
    assert.deepEqual(await call(Object.fromEntries(Object.entries(payload).reverse())), saved);
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("idempotent-rejection", async ({ call, send, state }) => {
    const payload = write(reserve());
    const refusal = await call(payload, false);
    await send(recv());
    assert.deepEqual(await call(payload, false), refusal);
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("rid-conflict", async ({ call, state }) => {
    const payload = write(recv());
    const saved = await call(payload);
    await call({ ...payload, lot: "X" }, false);
    await call({ ...advance(6), rid: payload.rid }, false);
    assert.deepEqual(await call(payload), saved);
    await state([["W", "A", 6, 4, 0]]);
  });
  await check("retry-after-transition", async ({ send, call, state }) => {
    const payload = write(reserve());
    await send(recv());
    const saved = await call(payload);
    await send(ship());
    assert.deepEqual(await call(payload), saved);
    await state([["W", "A", 6, 2, 0]]);
  });
  await check("log-rebuild", async ({ send, refuse, state }) => {
    await send(recv("A", 2, 1), recv("B", 8, 5), move(3), reserve("X1", 3, "X"), reserve(),
      ship(), reserve("S"), release("S"), advance(1), reserve("X2", 1, "X"));
    await refuse(release("X1"));
    const rows = [["W", "B", 5, 5, 0], ["X", "B", 5, 1, 1]];
    const orders = [["X2", "X", [["B", 1]]]];
    await state(rows, orders, 1, "replay");
    await state(rows, orders, 1);
  });
  await check("last-unit-race", async ({ send, race, call, state }) => {
    await send(recv("A", 1));
    const inputs = ["RA", "RB"].map(id => write(reserve(id, 1)));
    const result = await race(...inputs);
    assert.equal(result.filter(item => item.ok).length, 1);
    for (const [index, input] of inputs.entries()) assert.deepEqual(await call(input, result[index].ok), result[index]);
    const winner = inputs[result.findIndex(item => item.ok)].order;
    for (const op of ["stock", "replay"]) await state([["W", "A", 6, 1, 1]], [[winner, "W", [["A", 1]]]], 0, op);
  });
  await check("same-rid-race", async ({ send, race, state }) => {
    await send(recv());
    const input = write(move(2));
    const [a, b] = await race(input, input);
    assert.ok(a.ok);
    assert.deepEqual(a, b);
    await state([["W", "A", 6, 2, 0], ["X", "A", 6, 2, 0]]);
  });
  await check("deterministic-sequence", async ({ call, state }) => {
    for (let i = 1; i <= 10; i++) {
      const order = "T-" + i;
      const commands = [recv("lot-" + i, 4, i), move(2), reserve(order, 2, "X"),
        move(1, "X", "W"), i % 2 ? release(order) : ship(order), advance(i)];
      for (const [index, command] of commands.entries()) {
        const start = performance.now();
        await call(write(command), index !== 3);
        timings.push(performance.now() - start);
      }
    }
    await state([], [], 10);
    await state([], [], 10, "replay");
  });
} finally {
  await rm(scratch, { recursive: true, force: true });
}
const sorted = timings.toSorted((a, b) => a - b);
const latency = q => Math.round(sorted[Math.ceil(q * sorted.length) - 1] * 100) / 100;
const passed = checks.filter(item => item.pass).length;
console.log(JSON.stringify({
  passed, total: checks.length, failures: checks.filter(item => !item.pass),
  cli: checks.at(-1).pass ? {
    count: timings.length, p50Ms: latency(0.5), p95Ms: latency(0.95), elapsedMs: Math.round(timings.reduce((a, b) => a + b)),
  } : null,
}));
if (passed !== checks.length) process.exitCode = 1;
