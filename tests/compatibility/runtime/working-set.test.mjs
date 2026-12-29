import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { answer, names, observations, scope, tool } from "../coordination/scenario.mjs";
import { begin, chat, configure, messages, model, project, result, runPath, sessionPath, workspace } from "../providers/service.mjs";

test("a batch keeps its ordered receipts, then only archives the complete selected exchange", async (t) => {
  const { folder, restart } = await project(t);
  const paths = Array.from({ length: 5 }, (_, i) => "note-" + i + ".md");
  for (const path of paths) await writeFile(join(folder, path), "payload for " + path);
  let round = 0;
  const fixture = await chat(t, (input) => {
    const policy = scope(input);
    if (policy) return policy;
    const values = observations(input);
    switch (++round) {
      case 1: {
        const batch = tool("read", { path: paths[0] });
        for (const path of paths.slice(1)) {
          batch.choices[0].message.tool_calls.push(...tool("read", { path }).choices[0].message.tool_calls);
        }
        return batch;
      }
      case 2:
        assert.deepEqual(values.map((v) => v.path), paths);
        assert.ok(!names(input).has("manage_context"));
        return tool("search_tools", { query: "manage_context", load: true });
      case 3:
        assert.ok(names(input).has("manage_context"));
        return tool("manage_context", { action: "inspect" });
      case 4: {
        const { revision, groups } = values.at(-1);
        const group = groups.find((g) => g.tools.length === 5);
        return tool("manage_context", { action: "archive", revision, groups: [group.id] });
      }
      case 5:
        assert.equal(values.at(-1).changed, 1);
        assert.ok(values.at(-1).saved_tokens_estimate > 0);
        assert.ok(!values.some((v) => v.path));
        assert.ok(!JSON.stringify(input.messages).includes("payload for"));
        return answer("Inspected five notes.");
      default:
        throw new Error("Unexpected additional request");
    }
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(client, "Inspect the five notes.", { workspace_id: await workspace(client, folder) });
    const run = await result(client, task);
    fixture.check();
    assert.equal(run.status, "succeeded", run.reason);
    const entries = (await messages(client, task)).flatMap((row) => row.content_blocks);
    assert.equal(entries.filter((b) => b.type === "tool_result" && b.tool_name === "read").length, 5);
    assert.equal(round, 5);
    const report = await client.get(runPath(task) + "/metrics");
    assert.equal(report.working_context.archived, 1);
    assert.ok(report.working_context.saved_tokens_estimate > 0);
    const contexts = await client.get(sessionPath(task) + "/contexts");
    const views = contexts.items.flatMap((item) => item.diagnostics).filter((d) => d.code === "working_context");
    assert.ok(views.some((v) => v.details.reused_groups > 0));
    assert.ok(views.every((v) => !JSON.stringify(v).includes("payload for")));
  });
});
