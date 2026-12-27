import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { test } from "node:test";
import { localModel } from "./fixture.mjs";
import { answer, begin, configure, messages, model, project, result, schema, settled } from "./service.mjs";

async function catalog(t, protocol, data) {
  const model = await localModel(t, () => ({ data, has_more: false }));
  const { restart } = await project(t);
  return restart(async (client) => {
    const provider = await configure(client, model.endpoint, { protocol });
    const path = "/providers/" + provider.id + "/models";
    const submitted = await client.post(path + "/discover", {});
    const job = await settled(client, submitted);
    model.check();
    assert.equal(job.status, "succeeded");
    const entries = schema("ModelPage", await client.get(path)).items;
    assert.deepEqual(model.calls, [{ method: "GET", path: "/v1/models", body: null }]);
    return { job, items: Object.fromEntries(entries.map((item) => [item.name, item])) };
  });
}

for (const protocol of ["openai_chat", "openai_responses"]) {
  test(protocol + " applies capability references only to an exact matching model", async (t) => {
    const ids = ["gpt-5.4", "GPT-5.4", "gpt-5.4-other", "claude-opus-4-6"];
    const { items } = await catalog(
      t,
      protocol,
      ids.map((id) => ({ id })),
    );
    const first = items[ids[0]];
    assert.equal(first.kind, "discovered");
    assert.equal(first.capability_source, "discovered");
    assert.equal(first.context_window_kind, "shared");
    assert.equal(first.context_window_tokens, 1_050_000);
    assert.equal(first.max_output_tokens, 128_000);
    assert.equal(first.max_input_tokens, null);
    assert.ok(first.vision && first.tool_calling && first.structured_output);
    assert.deepEqual(first.reasoning_effort_levels, ["none", "low", "medium", "high", "xhigh"]);
    assert.equal(first.metadata_sources.length, 1);
    assert.ok(first.metadata_sources[0].fields.includes("reasoning_effort_levels"));
    for (const id of ids.slice(1)) {
      const unknown = items[id];
      assert.deepEqual(unknown.metadata_sources, []);
      assert.equal(unknown.max_output_tokens, null);
      assert.equal(unknown.tool_calling, null);
      assert.equal(unknown.input_modalities, null);
    }
  });
}

test("an image generator does not inherit unrelated text limits or tool support", async (t) => {
  const { items } = await catalog(t, "openai_chat", [{ id: "gpt-image-2" }]);
  const image = items["gpt-image-2"];
  assert.deepEqual(image.input_modalities, ["text", "image", "pdf"]);
  assert.deepEqual(image.output_modalities, ["image"]);
  for (const field of ["reasoning", "tool_calling", "context_window_tokens"]) assert.equal(image[field], null);
});

test("provider limits and explicit negative capabilities override a bundled reference", async (t) => {
  const id = "claude-opus-4-6";
  const { items } = await catalog(t, "anthropic_messages", [
    {
      id,
      max_input_tokens: 64_000,
      max_tokens: 8_000,
      capabilities: { image_input: { supported: false }, thinking: { supported: false } },
    },
  ]);
  const profile = items[id];
  assert.equal(profile.context_window_kind, "input");
  assert.equal(profile.context_window_tokens, 64_000);
  assert.equal(profile.max_output_tokens, 8_000);
  assert.equal(profile.vision, false);
  assert.equal(profile.reasoning, false);
  assert.equal(profile.reasoning_effort_levels, null);
  assert.equal(profile.reasoning_effort_default, null);
  assert.equal(profile.tool_calling, true);
  assert.ok(!profile.input_modalities.includes("image"));
  const [observed, baseline] = profile.metadata_sources;
  assert.equal(observed.kind, "provider");
  assert.ok(observed.fields.includes("vision"));
  for (const key of ["reasoning_effort_levels", "vision", "max_output_tokens"]) {
    assert.ok(!baseline.fields.includes(key));
  }
});

test("the provider's effort ladder cannot inherit an incompatible reference default", async (t) => {
  const id = "claude-opus-4-6";
  const { items } = await catalog(t, "anthropic_messages", [
    {
      id,
      capabilities: {
        thinking: { supported: true },
        effort: { supported: true, low: { supported: true } },
      },
    },
  ]);
  const profile = items[id];
  assert.equal(profile.reasoning, true);
  assert.deepEqual(profile.reasoning_effort_levels, ["low"]);
  assert.equal(profile.reasoning_effort_default, null);
  assert.ok(!profile.metadata_sources[1].fields.includes("reasoning_effort_default"));
});

test("model discovery lists how many unrecognized profiles need capability details", async (t) => {
  const { job } = await catalog(t, "openai_chat", [{ id: "unrecognized" }]);
  assert.deepEqual(
    job.result.diagnostics.map((d) => [d.code, d.details.model_count]),
    [["model_capabilities_incomplete", 1]],
  );
});

test("a discovered model with a slash retains its name and provider ID through edit and restart", async (t) => {
  const name = "example/large-model";
  const peer = await localModel(t, ({ method, path, body }) => {
    if (method === "GET") {
      assert.equal(path, "/v1/models");
      return { data: [{ id: name, object: "model" }] };
    }
    assert.equal(path, "/v1/chat/completions");
    assert.equal(body.model, name);
    assert.equal(body.max_completion_tokens, 8192);
    const system = JSON.stringify(body.messages[0].content);
    if (system.includes("conversation title")) return answer("Greeting");
    return answer(system.includes("JSON") ? '{"status":"ok"}' : "OK");
  });
  const { restart } = await project(t);
  const edited = await restart(async (client) => {
    const before = await configure(client, peer.endpoint);
    const path = "/providers/" + before.id;
    const discovery = await settled(client, await client.post(path + "/models/discover", {}));
    assert.equal(discovery.status, "succeeded");
    assert.ok((await client.get(path + "/models")).items.some((r) => r.name === name && r.kind === "discovered"));
    const profile = model(name, { context_window_tokens: 65_536, max_output_tokens: 8192 });
    const update = {
      definition: { ...before.definition, model_profiles: [...before.definition.model_profiles, profile] },
    };
    const changed = schema("Provider", await client.patch(path, update));
    assert.equal(changed.version, before.version + 1);
    await client.get(path, {
      method: "PATCH",
      etag: '"' + before.version + '"',
      body: { enabled: false },
      id: randomUUID(),
      status: 412,
    });
    return changed;
  });
  await restart(async (client) => {
    const path = "/providers/" + edited.id;
    const stored = await client.get(path);
    assert.equal(stored.version, edited.version);
    assert.equal(stored.id, edited.id);
    assert.deepEqual(stored.definition.model_profiles.map((m) => m.name).sort(), [name, "fixture"]);
    const ref = edited.id + "/" + name;
    const probe = await settled(client, await client.post(path + "/tests", { test_kind: "chat", model_ref: ref }));
    assert.equal(probe.status, "succeeded");
    assert.equal(probe.result.valid, true);
    const session = await begin(client, "Hello", { model_ref: ref });
    assert.equal((await result(client, session)).status, "succeeded");
    assert.equal((await messages(client, session)).at(-1).content_blocks[0].text, "OK");
    assert.ok(peer.calls.filter((c) => c.method === "POST").length >= 2);
  });
});

test("a provider test cannot silently use another account's model", async (t) => {
  const a = await localModel(t, () => assert.fail("Unexpected first request"));
  const b = await localModel(t, () => assert.fail("Unexpected second request"));
  const { restart } = await project(t);
  await restart(async (client) => {
    const first = await configure(client, a.endpoint);
    const second = await configure(client, b.endpoint, { name: "second" });
    const input = { test_kind: "chat", model_ref: second.id + "/fixture" };
    await client.post("/providers/" + first.id + "/tests", input, randomUUID(), [400, 403, 422]);
  });
  assert.equal(a.calls.length + b.calls.length, 0);
});

for (const installed of [true, false]) {
  test(
    "editing an inactive Bedrock profile preserves " +
      (installed ? "the assigned" : "an absent") +
      " integration reference",
    async (t) => {
      const { restart } = await project(t);
      const peer = await localModel(t, () => assert.fail("Editing an inactive connection called the provider"));
      const prior = installed ? "sdk_" + "b".repeat(64) : null;
      const definition = {
        name: "offline-bedrock",
        protocol: "bedrock_converse",
        integration_id: "chatbedrock",
        bedrock: { region: "us-west-2" },
        model_profiles: [],
        ...(installed ? { sdk_runtime_ref: prior } : {}),
      };
      const saved = await restart((client) => configure(client, peer.endpoint, definition, { enabled: false }));
      const path = "/providers/" + saved.id;
      await restart(async (client) => {
        const actual = await client.get(path);
        assert.equal(actual.definition.sdk_runtime_ref ?? null, prior);
        await client.get(path, {
          method: "PATCH",
          etag: '"' + actual.version + '"',
          status: [400, 422],
          body: { definition: { ...actual.definition, sdk_runtime_ref: "untrusted" } },
        });
        const changed = await client.patch(path, {
          definition: { ...actual.definition, bedrock: { region: "eu-west-1" } },
        });
        assert.equal(changed.definition.sdk_runtime_ref ?? null, prior);
        assert.equal(changed.enabled, false);
      });
      assert.equal(peer.calls.length, 0);
    },
  );
}
