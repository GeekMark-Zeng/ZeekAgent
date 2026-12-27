import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { test } from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { localModel, reply } from "./fixture.mjs";
import { answer, configure, project, schema, settled } from "./service.mjs";

function healthy({ path, body }) {
  assert.equal(path, "/v1/chat/completions");
  assert.equal(body.max_completion_tokens, 128_000);
  return answer(body.messages[0].content.includes("JSON") ? '{"status":"ok"}' : "OK");
}

// Inspect only the stopped, temporary service. No request bodies are stored by this fixture.
function receipts(profile) {
  const db = new DatabaseSync(join(profile, "native.sqlite3"), { readOnly: true });
  try {
    return db
      .prepare("SELECT provider_id, ordinal, request_digest, receipt_json FROM zeek_model_requests ORDER BY rowid")
      .all();
  } finally {
    db.close();
  }
}

test("a completed model probe survives service restart without a second charge", async (t) => {
  const { restart } = await project(t);
  const peer = await localModel(t, healthy);
  const id = randomUUID();
  const { task, path, result } = await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    const path = "/providers/" + provider.id + "/tests";
    const task = schema("JobAccepted", await client.post(path, {}, id));
    const result = await settled(client, task);
    assert.equal(result.status, "succeeded");
    assert.equal(result.result.valid, true);
    assert.equal(result.result.usage.total_tokens, 50);
    return { task, path, result };
  });
  await restart(async (client) => {
    assert.deepEqual(await client.post(path, {}, id), task);
    assert.deepEqual(await settled(client, task), result);
  });
  assert.equal(peer.calls.length, 2);
});

test("losing a probe response keeps the request unresolved across restart and blocks replay", async (t) => {
  const { restart } = await project(t);
  const peer = await localModel(t, () => null);
  const { task, attempted } = await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    const task = await client.post("/providers/" + provider.id + "/tests", {});
    const attempted = await settled(client, task);
    assert.equal(attempted.status, "recovery_required");
    return { task, attempted };
  });
  await restart(async (client) => {
    assert.deepEqual(await settled(client, task), attempted);
    await client.post("/jobs/" + task.job_id + "/resume", { expected_version: attempted.version }, randomUUID(), 409, {
      etag: '"' + attempted.version + '"',
    });
  });
  assert.equal(peer.calls.length, 1);
});

test("a post-dispatch catalog disconnect requires recovery of the exact observed GET", async (t) => {
  const { restart } = await project(t);
  const peer = await localModel(t, () => null);
  await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    const task = await client.post("/providers/" + provider.id + "/models/discover", {});
    const job = await settled(client, task);
    assert.equal(job.status, "recovery_required");
    const records = await client.get("/jobs/" + task.job_id + "/operations");
    assert.deepEqual(
      records.items.map((op) => op.status),
      ["unknown"],
    );
  });
  assert.deepEqual(peer.calls, [{ method: "GET", path: "/v1/models", body: null }]);
});

test("a catalog deadline after receipt of the GET remains unresolved rather than retried", async (t) => {
  const { restart } = await project(t);
  const gate = Promise.withResolvers();
  const peer = await localModel(t, async () => {
    await gate.promise;
    return { data: [] };
  });
  await restart((client) => client.patch("/service/settings", { limits: { tool_timeout_seconds: 1 } }));
  await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    try {
      const queued = await client.post("/providers/" + provider.id + "/models/discover", {});
      const job = await settled(client, queued);
      assert.equal(job.status, "recovery_required");
      const operations = await client.get("/jobs/" + queued.job_id + "/operations");
      assert.deepEqual(
        operations.items.map((op) => op.status),
        ["unknown"],
      );
      assert.deepEqual(peer.calls, [{ method: "GET", path: "/v1/models", body: null }]);
    } finally {
      gate.resolve();
    }
  });
});

test("a capability probe cannot pass on truncated text", async (t) => {
  const { restart } = await project(t);
  const peer = await localModel(t, () => {
    const response = answer("partial");
    response.choices[0].finish_reason = "length";
    return response;
  });
  await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    const job = await settled(client, await client.post("/providers/" + provider.id + "/tests", {}));
    assert.equal(job.result.valid, false);
  });
  assert.equal(peer.calls.length, 1);
});

test("a provider-wide probe uses one deadline across its successive checks", async (t) => {
  const { restart } = await project(t);
  const peer = await localModel(t, async (input) => {
    await delay(720);
    return healthy(input);
  });
  const provider = await restart(async (client) => {
    await client.patch("/service/settings", { limits: { tool_timeout_seconds: 1 } });
    return configure(client, peer.endpoint);
  });
  const done = await restart(async (client) =>
    settled(client, await client.post("/providers/" + provider.id + "/tests", {})),
  );
  assert.equal(done.result.valid, false);
  assert.equal(done.result.diagnostics[0].code, "provider_test_timeout");
});

test("malformed JSON at the last probe step preserves both independent wire receipts", async (t) => {
  const { restart, profile } = await project(t);
  const peer = await localModel(t, (input) =>
    input.body.messages[0].content.includes("JSON") ? reply(200, '{"missing":') : healthy(input),
  );
  await restart(async (client) => {
    const provider = await configure(client, peer.endpoint);
    const job = await settled(client, await client.post("/providers/" + provider.id + "/tests", {}));
    assert.equal(job.status, "failed");
  });
  const records = receipts(profile);
  assert.equal(records.length, 2);
  for (const row of records) {
    const record = JSON.parse(row.receipt_json);
    assert.equal(record.ordinal, row.ordinal);
    assert.equal(record.request_digest, row.request_digest);
    assert.match(record.response_digest, /^sha256:[a-f0-9]{64}$/);
  }
});

test("routing and the selected provider keep separate receipts and only the latter sees messages", async (t) => {
  const { restart, profile } = await project(t);
  const peer = await localModel(t, healthy);
  const router = await localModel(t, () => ({ model_id: "one" }));
  const [routerId, leafId] = await restart(async (client) => {
    const leaf = await configure(client, peer.endpoint);
    const root = await configure(client, router.endpoint, {
      name: "router",
      protocol: "kalibr_router",
      integration_id: "chatkalibr",
      sdk_runtime_ref: "sdk_" + "a".repeat(64),
      model_profiles: leaf.definition.model_profiles,
      kalibr: { tenant_id: "tenant-a", goal: "fixed", paths: { one: "controlled/fixture" } },
    });
    const job = await settled(client, await client.post("/providers/" + root.id + "/tests", {}));
    assert.equal(job.status, "succeeded");
    assert.equal(job.result.valid, true);
    return [root.id, leaf.id];
  });
  assert.equal(peer.calls.length, 2);
  assert.equal(router.calls.length, 2);
  assert.ok(router.calls.every(({ body }) => !Object.hasOwn(body, "messages")));
  assert.deepEqual(
    receipts(profile).map((r) => [r.provider_id, r.ordinal, r.receipt_json !== null]),
    [
      [routerId, 0, true],
      [leafId, 128, true],
      [routerId, 1, true],
      [leafId, 129, true],
    ],
  );
});
