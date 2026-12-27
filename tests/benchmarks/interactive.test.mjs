import test from "node:test";
import assert from "node:assert/strict";
import { startMixedModel } from "../client/helpers/mixed-load-model.mjs";
import { distribution } from "./studio.mjs";
import { keepScope } from "./release-model.mjs";

test("interactive replay keeps the offered tool scope before issuing browser actions", async (t) => {
  const model = await startMixedModel();
  t.after(() => model.close());
  const response = await fetch(model.endpoint + "/chat/completions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ messages: [], tools: [{ function: { name: "resolve_task_scope" } }] }),
  });
  const calls = (await response.text())
    .split("\n")
    .filter((line) => line.includes("tool_calls"))
    .flatMap((line) => JSON.parse(line.slice(6)).choices[0].delta.tool_calls ?? []);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].function.name, "resolve_task_scope");
  assert.deepEqual(JSON.parse(calls[0].function.arguments), keepScope);
});

test("the two-window gate measures the upper percentile over all 24 trusted clicks", () => {
  const points = Array.from({ length: 24 }, (_, i) => ({ ms: i + 1 }));
  assert.deepEqual(distribution(points, "ms"), { samples: 24, median: 12.5, p95: 23, max: 24 });
});
