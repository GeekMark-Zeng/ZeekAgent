import test from "node:test";
import { Server } from "node:http";
import assert from "node:assert/strict";
import { mixedPrompt, startMixedModel } from "../client/helpers/mixed-load-model.mjs";
import { continueBrowserRun } from "../client/helpers/mixed-load-controls.mjs";
import { distribution, panelCommits } from "./studio.mjs";
import { observedWait } from "../client/helpers/hyperagent-mixed-timing.cjs";
import { keepScope } from "./release-model.mjs";

test("instruction traffic cannot hide a missing, stale or repeated detail read", () => {
  const detail = { start: 20, end: 24, detail: true, status: 200 };
  const history = { ...detail, detail: false };
  const sample = (...requests) => observedWait({ detailMs: 62, contentMs: 30 }, requests, { start: 10, end: 72 });
  assert.equal(sample(detail, history).verifiedDetail, true);
  assert.equal(sample(history, history).verifiedDetail, false);
  assert.equal(sample({ ...detail, start: 1, end: 4 }, history).verifiedDetail, false);
  assert.equal(sample({ ...detail, status: 409 }).verifiedDetail, false);
  assert.equal(sample({ ...detail, end: 80 }).verifiedDetail, false);
  assert.equal(sample(detail, detail).verifiedDetail, false);
});

async function fixture(t, options) {
  const model = await startMixedModel({ cycles: 12, recovery: false, ...options });
  t.after(() => model.close());
  return {
    metrics: model.metrics,
    async call(messages, names) {
      const tools = names.map((name) => ({ function: { name } }));
      const response = await fetch(model.endpoint + "/chat/completions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages, tools }),
        signal: AbortSignal.timeout(3000),
      });
      assert.equal(response.status, 200);
      const calls = (await response.text())
        .split("\n")
        .filter((line) => line.includes("tool_calls"))
        .flatMap((line) => JSON.parse(line.slice(6)).choices[0].delta.tool_calls ?? []);
      assert.equal(calls.length, 1);
      const { id, function: fn } = calls[0];
      return { id, name: fn.name, args: JSON.parse(fn.arguments) };
    },
  };
}

test("a blocked ephemeral port is replaced before exposing the local model to Fetch", async (t) => {
  const address = Server.prototype.address;
  let rejected;
  t.mock.method(Server.prototype, "address", function () {
    if (rejected || !this.listening) return address.call(this);
    rejected = this;
    return { address: "127.0.0.1", port: 10080, family: "IPv4" };
  });
  const model = await startMixedModel();
  t.after(() => model.close());
  assert.notEqual(new URL(model.endpoint).port, "10080");
  assert.equal(rejected.listening, false);
  assert.equal(model.metrics.requests, 0);
});

test("exhausted loopback choices leave no listener behind", async (t) => {
  const pending = new Set();
  t.mock.method(Server.prototype, "address", function () {
    pending.add(this);
    return { address: "127.0.0.1", port: 10080, family: "IPv4" };
  });
  await assert.rejects(startMixedModel(), /Fetch-compatible/);
  assert.equal(pending.size, 8);
  assert.ok([...pending].every((server) => !server.listening));
});

test("interactive replay keeps the offered tool scope before issuing browser actions", async (t) => {
  const model = await fixture(t);
  const call = await model.call([], ["resolve_task_scope"]);
  assert.equal(call.name, "resolve_task_scope");
  assert.deepEqual(call.args, keepScope);
});

test("a renderer clock offset cannot hide host requests or change the frame gate", () => {
  // Two overlapping reads, a request already closed before active measurement,
  // and a read still outstanding when the client returned the measured detail.
  const reads = [{ start: 240, end: 241 }, { start: 251, end: 253 }, { start: 252, end: 255 }, { start: 310 }];
  for (const clickStartMs of [226, 266, 250]) {
    const result = observedWait({ clickStartMs, detailMs: 62, contentMs: 32, expandedMs: 61 },
      reads, { start: 250, end: 312 });
    assert.equal(result.taskRequests, 3);
    assert.equal(result.serviceWaitMs, 6);
    assert.equal(result.expandedMs, 61);
    assert.equal(result.detailMs, 62);
  }
});

test("the two-window gate measures the upper percentile over all 24 trusted clicks", () => {
  const points = Array.from({ length: 24 }, (_, i) => ({ ms: i + 1 }));
  assert.deepEqual(distribution(points, "ms"), { samples: 24, median: 12.5, p95: 23, max: 24 });
});

test("a two-window sample cannot substitute frame timing for a missing or late content update", () => {
  const sample = { queueMs: 2, shellCommitMs: 8, detailCommitMs: 12, shellMs: 32, contentMs: 33 };
  assert.equal(panelCommits([sample]).detailCommitMs.p95, 12);
  for (const detailCommitMs of [undefined, 1, 34]) {
    assert.throws(() => panelCommits([{ ...sample, detailCommitMs }]), /requested detail/);
  }
});

test("interactive replay discovers the browser rather than reporting success before any receipt", async (t) => {
  const model = await fixture(t);
  const call = await model.call([{ role: "user", content: mixedPrompt(2, 12) }], ["search_tools"]);
  assert.equal(call.name, "search_tools");
  assert.deepEqual(call.args, { query: "run_browser", load: true });
});

function completed(messages, id, name) {
  messages.push({ role: "assistant", tool_calls: [{ id, function: { name } }] });
  const receipt = name === "run_browser" ? { process_id: id, exit_code: 0, artifacts: ["screenshot"] } : {};
  messages.push({ role: "tool", tool_call_id: id, content: JSON.stringify(receipt) });
}

test("interactive recovery pauses on three completed local reads before the third browser call", async (t) => {
  const model = await fixture(t, { recovery: true, cycles: 3 });
  const messages = [{ role: "user", content: mixedPrompt(0, 3) }];
  completed(messages, "first", "run_browser");
  completed(messages, "second", "run_browser");
  for (const expected of ["read_file", "read_file", "read_file", "run_browser"]) {
    const { id, name, args } = await model.call(messages, ["read_file", "run_browser"]);
    assert.equal(name, expected);
    if (expected === "read_file") assert.deepEqual(args, { path: "missing-for-recovery.txt" });
    completed(messages, id, expected);
  }
  assert.equal(model.metrics.recoveryReads, 3);
  assert.equal(model.metrics.tools, 1);
  assert.deepEqual(model.metrics.errors, []);
});

test("a verifier without current browser receipts reports missing evidence instead of replaying the page", async (t) => {
  const model = await fixture(t, { cycles: 1 });
  const assigned = mixedPrompt(0, 1)
    .split(/(?<=\.) /)
    .map((requirement, i) => ({ requirement, label: "p" + (i + 1) }));
  const messages = [
    { role: "system", content: "You are the independent read-only verifier." },
    { role: "user", content: JSON.stringify({ assigned, changed_files: [], current_execution: [] }) },
  ];
  const call = await model.call(messages, ["run_browser", "submit_verification", "report_missing_evidence"]);
  assert.equal(call.name, "report_missing_evidence");
  assert.equal(model.metrics.tools, 0);
});

test("interactive recovery refuses to send a continuation for a replaced checkpoint", async () => {
  const original = {
    id: "run",
    status: "paused",
    version: 11,
    generation: 1,
    checkpoint_sync: "confirmed",
    checkpoint_ref: { checkpoint_id: "first" },
  };
  const commands = [];
  const request = async (path, body) => {
    if (path === "/runs/run/operations?limit=100") return { items: [] };
    if (body) return commands.push(path);
    if (!commands.length) return original;
    return { ...original, status: "cancelled", version: 12, checkpoint_ref: { checkpoint_id: "replaced" } };
  };
  await assert.rejects(continueBrowserRun(request, "run"), { code: "ERR_ASSERTION" });
  assert.deepEqual(commands, ["/runs/run/cancel"]);
});
