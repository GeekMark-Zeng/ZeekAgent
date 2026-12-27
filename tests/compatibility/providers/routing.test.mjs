import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { test } from "node:test";
import { withService } from "../../benchmarks/native-service.mjs";
import { barrier } from "../coordination/scenario.mjs";
import { events, localModel, reply } from "./fixture.mjs";
import {
  answer,
  begin,
  chat,
  configure,
  final,
  messages,
  model,
  project,
  result,
  runPath,
  sessionPath,
  settled,
  wait,
  workspace,
} from "./service.mjs";

const limited = (delay = "0") => reply(429, {}, { "Retry-After": delay });
const fallback = {
  model_profiles: [model(), model("reserve")],
  fallback_model_refs: ["controlled/reserve"],
};

test("a damaged proxy setting on restart cannot disclose or replace a session during compression", async (t) => {
  const { profile } = await project(t);
  // This reserved name is only an HTTP request target. The fixture never forwards requests.
  const route = "http://fixture.invalid/v1";
  const proxy = await localModel(t, ({ path, method }) => {
    assert.equal(method, "POST");
    assert.equal(path, route + "/chat/completions");
    return answer("Confirmed.");
  });
  const oneSession = (invalidBypass, run) =>
    withService(profile, run, { testProxy: { endpoint: proxy.endpoint, invalidBypass } });
  const { path, observed } = await oneSession(false, async (client) => {
    await configure(client, proxy.endpoint, { base_url: route });
    const task = await begin(client, "Original station question.");
    assert.equal((await result(client, task)).status, "succeeded");
    assert.equal((await settled(client, task.title_job_id)).status, "succeeded");
    const path = sessionPath(task);
    const next = await client.post(path + "/turns", {
      input: { content_blocks: [{ type: "text", text: "Recent report." }] },
      development_action: "new",
    });
    assert.equal((await wait(client, "/runs/" + next.run_id, final)).status, "succeeded");
    return { path, observed: await client.get(path + "/context") };
  });
  const count = proxy.calls.length;
  assert.ok(count >= 3);
  await oneSession(true, async (client) => {
    const result = await client.post(
      path + "/context/compressions",
      { expected_context_version: observed.version, action: "preview" },
      randomUUID(),
      503,
      { etag: '"' + observed.version + '"' },
    );
    assert.equal(result.error.details.reason, "invalid_system_proxy");
    assert.equal(result.error.retryable, false);
    assert.doesNotMatch(JSON.stringify(result.error), /invalid\/exception|127\.0\.0\.1/);
    assert.deepEqual(await client.get(path + "/context"), observed);
  });
  assert.equal(proxy.calls.length, count);
  proxy.check();
});

test("after a rate limit, the configured fallback is charged separately without replacing the session model", async (t) => {
  const { restart } = await project(t);
  const peer = await chat(t, ({ model }) => (model === "fixture" ? limited() : answer("Ready.")));
  await restart(async (client) => {
    await configure(client, peer.endpoint, fallback);
    const task = await begin(client, "Hello");
    const run = await result(client, task);
    assert.equal(run.status, "succeeded");
    assert.equal((await client.get(sessionPath(task))).model_ref, "controlled/fixture");
    assert.equal((await client.get(sessionPath(task) + "/context")).model_ref, "controlled/reserve");
    assert.equal(run.usage.total_tokens, null);
    const metrics = await client.get(runPath(task) + "/metrics");
    assert.deepEqual(metrics.partial_usage.total_tokens, { known_sum: 25, reported_requests: 1 });
    const attempts = await client.get(runPath(task) + "/attempts");
    assert.deepEqual(
      attempts.items
        .filter((x) => x.kind === "model")
        .map((x) => [x.model_ref, x.status])
        .sort(),
      [
        ["controlled/fixture", "failed"],
        ["controlled/reserve", "succeeded"],
      ],
    );
  });
  assert.deepEqual(
    peer.exchanges.map((p) => p.model),
    ["fixture", "reserve"],
  );
});

test("a fallback must support the same tool contract, effort and token limits", async (t) => {
  const { restart } = await project(t);
  const peer = await chat(t, (_, n) => (n === 1 ? limited() : answer("Ready.")));
  const profile = (name, fields) =>
    model(name, {
      tool_calling: true,
      reasoning: true,
      reasoning_effort_levels: ["low", "high"],
      reasoning_effort: "low",
      ...fields,
    });
  const profiles = [
    profile("fixture"),
    profile("tool-free", { tool_calling: false }),
    profile("small", { context_window_tokens: 128_001 }),
    profile("short", { max_output_tokens: 127_999 }),
    profile("limited", { reasoning_effort_levels: ["low"] }),
    profile("reserve"),
  ];
  await restart(async (client) => {
    const first = await configure(client, peer.endpoint, {
      model_profiles: profiles,
      fallback_model_refs: profiles.map((p) => "controlled/" + p.name),
    });
    const task = await begin(client, "Hello", {
      model_ref: first.id + "/fixture",
      reasoning_effort: "high",
      harness_mode: "standard",
    });
    assert.equal((await result(client, task)).status, "succeeded");
  });
  assert.deepEqual(
    peer.exchanges.map((p) => p.model),
    ["fixture", "reserve"],
  );
  const [first, second] = peer.exchanges;
  assert.ok(first.tools.length > 0);
  assert.equal(first.reasoning_effort, "high");
  assert.deepEqual(second, { ...first, model: "reserve" });
});

for (const [status, terminal] of [
  [401, "failed"],
  [408, "recovery_required"],
  [503, "recovery_required"],
]) {
  test("HTTP " + status + " cannot expose an uncertain request to an alternate provider", async (t) => {
    const { restart } = await project(t);
    const primary = await chat(t, () => reply(status, { error: { message: "Private upstream detail" } },
      { "Retry-After": "0", "x-request-id": "do-not-expose" }));
    const other = await chat(t, () => assert.fail("An unresolved exchange was forwarded"));
    await restart(async (client) => {
      await configure(client, other.endpoint, { name: "second" });
      await configure(client, primary.endpoint, { fallback_model_refs: ["second/fixture"] });
      const task = await begin(client, "Hello");
      assert.equal((await result(client, task)).status, terminal);
      if (terminal === "recovery_required") {
        const attempts = (await client.get(runPath(task) + "/attempts")).items;
        const problem = attempts.find(a => a.error?.code === "operation_result_unknown")?.error;
        assert.deepEqual(problem?.details, { failure_kind: "model_http", http_status: status });
        assert.doesNotMatch(JSON.stringify(problem), /Private upstream detail|do-not-expose/);
      }
    });
    assert.equal(primary.exchanges.length, 1);
    assert.equal(other.calls.length, 0);
  });
}

for (const [kind, response, expected] of [
  ["lost response", null, { failure_kind: "model_network" }],
  ["wrong media type", reply(200, "untrusted", { "Content-Type": "text/html" }),
    { failure_kind: "model_invalid_response", http_status: 200 }],
]) {
  test("an unconfirmed " + kind + " retains a bounded cause and cannot dispatch twice", async (t) => {
    const { restart } = await project(t);
    const peer = await chat(t, () => response);
    await restart(async (client) => {
      await configure(client, peer.endpoint);
      const task = await begin(client, "Hello");
      assert.equal((await result(client, task)).status, "recovery_required");
      const attempts = (await client.get(runPath(task) + "/attempts")).items;
      const problem = attempts.find(a => a.error?.code === "operation_result_unknown")?.error;
      assert.deepEqual(problem?.details, expected);
      assert.doesNotMatch(JSON.stringify(problem), /untrusted/);
    });
    assert.equal(peer.exchanges.length, 1);
  });
}

test("alternate routes share one retry slot even when each advertises another route", async (t) => {
  const { restart } = await project(t);
  const primary = await chat(t, () => limited());
  const other = await chat(t, () => limited());
  await restart(async (client) => {
    await configure(client, other.endpoint, {
      ...fallback,
      name: "second",
      fallback_model_refs: ["controlled/fixture"],
    });
    await configure(client, primary.endpoint, {
      ...fallback,
      fallback_model_refs: ["second/reserve", "controlled/reserve"],
    });
    const task = await begin(client, "Hello");
    assert.equal((await result(client, task)).status, "failed");
  });
  assert.deepEqual(
    primary.exchanges.map((p) => p.model),
    ["fixture"],
  );
  assert.deepEqual(
    other.exchanges.map((p) => p.model),
    ["reserve"],
  );
});

for (const [delay, count] of [
  ["1", 2],
  ["120", 1],
  ["unknown", 1],
]) {
  test("rate limit retries remain bounded for Retry-After " + delay, async (t) => {
    const { restart } = await project(t);
    const times = [];
    const peer = await chat(t, () => {
      times.push(performance.now());
      return limited(delay);
    });
    await restart(async (client) => {
      await configure(client, peer.endpoint);
      assert.equal((await result(client, await begin(client, "Say hello."))).status, "failed");
    });
    assert.equal(times.length, count);
    if (count === 2) {
      assert.ok(times[1] - times[0] >= 990);
      assert.deepEqual(peer.exchanges[1], peer.exchanges[0]);
    }
  });
}

test("cancelling a model wait does not release a second paid request", async (t) => {
  const { restart } = await project(t);
  const peer = await chat(t, () => limited("20"));
  await restart(async (client) => {
    await configure(client, peer.endpoint);
    const task = await begin(client, "Say hello.");
    const path = runPath(task);
    await wait(client, path + "/operations", (data) => data.items.some((op) => op.status === "failed"), 5000);
    const current = await client.get(path);
    const payload = {
      expected_version: current.version,
      expected_generation: current.generation,
      reason: "Cancel during provider wait.",
    };
    await client.post(path + "/cancel", payload, randomUUID(), 202, { etag: '"' + current.version + '"' });
    assert.equal((await result(client, task)).status, "cancelled");
  });
  assert.equal(peer.exchanges.length, 1);
});

for (const alias of ["North lab", "North%20lab"]) {
  test("alias " + alias + " preserves the model ID and session reference without double decoding", async (t) => {
    const { restart } = await project(t);
    const peer = await chat(t, () => answer("Ready."));
    const name = "family/model%2fplain";
    const reference = alias + "/" + name;
    await restart(async (client) => {
      await configure(client, peer.endpoint, { name: "North lab", model_profiles: [model(name)] });
      const task = await begin(client, "Hello", { model_ref: reference });
      assert.equal((await result(client, task)).status, "succeeded");
      assert.equal((await client.get(sessionPath(task))).model_ref, reference);
      assert.equal((await client.get(sessionPath(task) + "/context")).model_ref, reference);
    });
    assert.ok(peer.calls.length && peer.calls.every(({ body }) => body.model === name));
  });
}

test("an ambiguous encoded provider name never creates a session or submits a request", async (t) => {
  const { restart } = await project(t);
  const first = await chat(t, () => assert.fail("Unexpected direct match"));
  const second = await chat(t, () => assert.fail("Unexpected decoded match"));
  await restart(async (client) => {
    await configure(client, first.endpoint, { name: "North lab" });
    await configure(client, second.endpoint, { name: "North%20lab" });
    for (const alias of ["North%2520lab", "North%2Flab", "North%XXlab", "North%20lab"]) {
      const status = alias === "North%20lab" ? 409 : 422;
      await begin(client, "Hello", { model_ref: alias + "/fixture" }, randomUUID(), status);
    }
    assert.deepEqual((await client.get("/sessions")).items, []);
  });
  assert.equal(first.calls.length + second.calls.length, 0);
});

test("a workspace override cannot redirect a user-level fallback", async (t) => {
  const { restart, folder } = await project(t);
  const primary = await chat(t, (_, n) => (n === 1 ? limited() : answer("Ready.")));
  const other = await chat(t, () => assert.fail("Unexpected workspace redirection"));
  await restart(async (client) => {
    const owner = await workspace(client, folder);
    await configure(
      client,
      other.endpoint,
      { name: "second", model_profiles: [model("reserve")] },
      { write_scope: { scope: "workspace", workspace_id: owner } },
    );
    await configure(client, primary.endpoint, {
      ...fallback,
      fallback_model_refs: ["second/reserve", "controlled/reserve"],
    });
    const task = await begin(client, "Hello", { workspace_id: owner });
    assert.equal((await result(client, task)).status, "succeeded");
  });
  assert.deepEqual(
    primary.exchanges.map((p) => p.model),
    ["fixture", "reserve"],
  );
  assert.equal(other.calls.length, 0);
});

test("a primary route disabled during rate-limit backoff cannot release an alternate", async (t) => {
  const { restart } = await project(t);
  const primary = await chat(t, () => limited("1"));
  const other = await chat(t, () => assert.fail("Unexpected fallback"));
  await restart(async (client) => {
    await configure(client, other.endpoint, { name: "second" });
    const route = await configure(client, primary.endpoint, { fallback_model_refs: ["second/fixture"] });
    const task = await begin(client, "Hello");
    const path = runPath(task) + "/operations";
    await wait(client, path, (page) => page.items.some((op) => op.status === "failed"), 5000);
    await client.patch("/providers/" + route.id, { enabled: false });
    assert.notEqual((await result(client, task)).status, "succeeded");
    assert.equal((await client.get(path)).items[0].status, "failed");
  });
  assert.equal(other.calls.length, 0);
});

function streamText(text) {
  const first = { index: 0, delta: { role: "assistant", content: text } };
  const second = { index: 0, delta: {}, finish_reason: "stop" };
  return events([
    "data: " + JSON.stringify({ choices: [first] }),
    "data: " + JSON.stringify({ choices: [second], usage: answer("ready").usage }),
    "data: [DONE]",
  ]);
}

for (const format of ["JSON", "SSE"]) {
  test("disabling the alternate suppresses a late " + format + " reply while retaining its usage", async (t) => {
    const { restart } = await project(t);
    const primary = await chat(t, () => limited());
    await restart(async (client) => {
      const other = await chat(t, async () => {
        await client.patch("/providers/" + route.id, { enabled: false });
        return format === "SSE" ? streamText("Do not deliver.") : answer("Do not deliver.");
      });
      const route = await configure(client, other.endpoint, { name: "second" });
      await configure(client, primary.endpoint, { fallback_model_refs: ["second/fixture"] });
      const task = await begin(client, "Hello");
      const path = runPath(task);
      assert.notEqual((await result(client, task)).status, "succeeded");
      assert.equal(other.calls.length, 1);
      const attempts = (await client.get(path + "/attempts")).items;
      assert.ok(attempts.some((a) => a.model_ref === "second/fixture" && a.error?.code === "permission_denied"));
      assert.ok(!JSON.stringify(await messages(client, task)).includes("Do not deliver."));
      const metrics = await client.get(path + "/metrics");
      assert.equal(metrics.partial_usage.total_tokens.known_sum, 25);
    });
  });
}

test("a revoked primary leaves its in-flight alternate unresolved and never forwards the reply", async (t) => {
  const { restart } = await project(t);
  const gate = barrier();
  const primary = await chat(t, () => limited());
  const other = await chat(t, async () => {
    await gate.pause();
    return answer("Do not deliver.");
  });
  await restart(async (client) => {
    await configure(client, other.endpoint, { name: "second" });
    const route = await configure(client, primary.endpoint, { fallback_model_refs: ["second/fixture"] });
    const task = await begin(client, "Hello");
    try {
      await gate.start();
      await client.patch("/providers/" + route.id, { enabled: false });
      assert.equal((await result(client, task)).status, "recovery_required");
    } finally {
      gate.release();
    }
    assert.equal(other.calls.length, 1);
    const operations = (await client.get(runPath(task) + "/operations")).items;
    assert.deepEqual(operations.map((op) => [op.normalized_action.model_ref, op.status]).sort(), [
      ["controlled/fixture", "failed"],
      ["second/fixture", "unknown"],
    ]);
    const attempts = (await client.get(runPath(task) + "/attempts")).items;
    assert.ok(attempts.some((a) => a.model_ref === "second/fixture" && a.error?.code === "operation_result_unknown"));
    assert.ok(!JSON.stringify(await messages(client, task)).includes("Do not deliver."));
  });
});
