import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import { existsSync } from "node:fs";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { test } from "node:test";
import { events, localModel, responses } from "./fixture.mjs";
import {
  answer,
  begin,
  chat,
  configure,
  messages,
  model,
  project,
  result,
  runPath,
  schema,
  sessionPath,
  settled,
  workspace,
} from "./service.mjs";

function stream(t, handle) {
  return localModel(t, ({ method, path, body }, index) => {
    assert.equal(method, "POST");
    assert.equal(path, "/v1/responses");
    assert.equal(body.store, false);
    assert.equal(body.stream, true);
    assert.equal(body.max_output_tokens, 128_000);
    assert.ok(!Object.hasOwn(body, "messages") && !Object.hasOwn(body, "response_format"));
    if (JSON.stringify(body.input[0].content).includes("conversation title")) {
      return responses(index, { text: "Manifest check" });
    }
    return responses(index, handle(body, index));
  });
}
const settings = { protocol: "openai_responses", model_profiles: [model("fixture", { tool_calling: true })] };

test("a request for JSON uses the configured schema without enabling strict generation", async (t) => {
  const { restart } = await project(t);
  const peer = await stream(t, (body) => ({
    text: JSON.stringify(body.input).includes("JSON") ? '{"status":"ok"}' : "OK",
  }));
  await restart(async (client) => {
    const provider = await configure(client, peer.endpoint, {
      protocol: "openai_responses",
      model_profiles: [model("fixture", { structured_output: true })],
    });
    const job = await settled(client, await client.post("/providers/" + provider.id + "/tests", {}));
    assert.equal(job.status, "succeeded");
    assert.equal(job.result.valid, true);
  });
  assert.equal(peer.calls.length, 2);
  const format = peer.calls[1].body.text.format;
  assert.equal(format.type, "json_schema");
  assert.ok(!Object.hasOwn(format, "strict"));
});

test("a completed function item in an incomplete response cannot produce a file", async (t) => {
  const { restart, folder } = await project(t);
  const peer = await stream(t, () => ({
    tool: "write",
    args: { path: "draft.txt", content: "incomplete" },
    incomplete: true,
  }));
  await restart(async (client) => {
    await configure(client, peer.endpoint, settings);
    const workspace_id = await workspace(client, folder);
    const task = await begin(client, "Write a draft in draft.txt.", {
      workspace_id,
      permission_level: "workspace_full",
    });
    const run = await result(client, task);
    assert.equal(run.status, "failed");
    assert.equal(run.usage.total_tokens, 1057);
    assert.equal(existsSync(join(folder, "draft.txt")), false);
    assert.equal((await client.get(runPath(task) + "/changes")).total, 0);
  });
});

test("Responses keeps developer and Goal verifier read pairs independent across a metered delivery", async (t) => {
  const { restart, folder } = await project(t);
  await writeFile(join(folder, "policy.md"), "Summary\r\nA signed manifest is required.\r\n");
  const observations = [];
  const peer = await stream(t, (body, index) => {
    const verifying = JSON.stringify(body.input[0].content).includes("independent read-only verifier");
    const pairs = body.input.filter((r) => r.call_id).map((r) => [r.type, r.call_id]);
    observations.push({ index, verifying, pairs });
    assert.ok(body.tools.every((tool) => tool.type === "function" && tool.strict === false));
    if (!pairs.length) {
      assert.ok(body.tools.some((tool) => tool.name === "read_file"));
      return { tool: "read_file", args: { path: "policy.md" } };
    }
    if (!verifying) return { text: "The manifest must be signed." };
    const instruction = body.input[1].content;
    const contract = JSON.parse(typeof instruction === "string" ? instruction : instruction[0].text);
    return {
      tool: "submit_verification",
      args: {
        observations: [
          {
            criterion_id: contract.assigned[0].criterion_id,
            finding: "A signature is required.",
            citations: [{ path: "policy.md", quote: "signed manifest" }],
          },
        ],
      },
    };
  });
  const { task, run } = await restart(async (client) => {
    await configure(client, peer.endpoint, settings);
    const task = await begin(client, "Read policy.md and identify the required manifest.", {
      workspace_id: await workspace(client, folder),
      harness_mode: "standard",
      verification_strategy: "goal",
    });
    const run = await result(client, task);
    peer.check();
    assert.equal(run.status, "succeeded");
    const report = run.phases.find((p) => p.details.reports)?.details.reports.acceptance.report;
    assert.equal(report.status, "passed");
    assert.match(JSON.stringify(report.acceptance_items), /policy\.md:2/);
    assert.equal(run.usage.total_tokens, 4 * 1057);
    assert.equal(run.usage.cache_read_tokens, 4 * 1024);
    return { task, run };
  });
  assert.deepEqual(
    observations.map((item) => item.verifying),
    [false, false, true, true],
  );
  for (const start of [0, 2]) {
    const first = observations[start];
    assert.deepEqual(first.pairs, []);
    assert.deepEqual(observations[start + 1].pairs, [
      ["function_call", "call_" + first.index],
      ["function_call_output", "call_" + first.index],
    ]);
  }
  await restart(async (client) => {
    const report = schema("RunMetrics", await client.get(runPath(task) + "/metrics"));
    assert.equal(report.activity.implementation.requests, 2);
    assert.equal(report.activity.verification.requests, 2);
    assert.equal(report.requests, 4);
    assert.deepEqual(report.usage, run.usage);
    const contexts = (await client.get(sessionPath(task) + "/contexts")).items;
    assert.equal(contexts.length, 4);
    for (const row of contexts) {
      const details = row.diagnostics.find((d) => d.code === "context_token_estimate").details;
      assert.ok(details.tool_tokens > 0 && details.tools_parameter_present);
      assert.ok(details.tool_names.includes("read_file"));
      if (details.activity === "verification") assert.ok(details.tool_names.includes("submit_verification"));
      assert.doesNotMatch(JSON.stringify(details), /signed manifest|policy\.md/);
    }
  });
});

test("a length-truncated chat stream preserves only a failed partial reply", async (t) => {
  const { restart } = await project(t);
  const peer = await chat(t, () =>
    events([
      'data: {"choices":[{"index":0,"delta":{"role":"assistant","content":"partial"}}]}',
      'data: {"choices":[{"index":0,"delta":{},"finish_reason":"length"}]}',
      "data: [DONE]",
    ]),
  );
  await restart(async (client) => {
    await configure(client, peer.endpoint);
    const task = await begin(client, "Tell me more.");
    assert.equal((await result(client, task)).status, "failed");
    const replies = (await messages(client, task)).filter((m) => m.role === "assistant");
    assert.equal(replies.length, 1);
    assert.equal(replies[0].status, "failed");
    assert.equal(replies[0].content_blocks[0].text, "partial");
  });
});

test("a replayed conversation is metered independently of the title and delivered once", async (t) => {
  const { restart } = await project(t);
  const peer = await chat(t, () => answer("Hello there"));
  const key = randomUUID();
  const first = await restart(async (client) => {
    await configure(client, peer.endpoint);
    const task = await begin(client, "Hi", {}, key);
    const run = await result(client, task);
    const title = await settled(client, task.title_job_id);
    assert.equal(run.status, "succeeded");
    assert.equal(title.status, "succeeded");
    assert.equal(title.result.title, "Conversation overview");
    assert.equal(title.result.usage.total_tokens, 25);
    assert.equal(run.usage.total_tokens, 25);
    const id = run.phases.at(-1).details.delivery.final_message_id;
    assert.ok((await messages(client, task)).some((m) => m.role === "assistant" && m.id === id));
    return task;
  });
  await restart(async (client) => {
    assert.deepEqual(await begin(client, "Hi", {}, key), first);
    assert.deepEqual(
      (await messages(client, first)).map((m) => m.content_blocks[0].text),
      ["Hi", "Hello there"],
    );
  });
  assert.equal(peer.calls.length, 2);
});
