// Paired, offline measurement. Run this identical driver in each source copy.
// Only the loopback model sees the generated notes. Report counts, never bodies.
import assert from "node:assert/strict";
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { checkedRuntime } from "./runtime.mjs";
import { answer, observations, scope, tool } from "../../tests/compatibility/coordination/scenario.mjs";
import {
  begin, chat, configure, model, project, result, sessionPath, workspace,
} from "../../tests/compatibility/providers/service.mjs";

const build = checkedRuntime();
const bytes = (v) => Buffer.byteLength(JSON.stringify(v));
const rounds = 12;
const width = 4;
const summary = "Combined observation for all inspected notes. " + "S".repeat(80);

for (const mode of ["standard", "sim"]) {
  test(mode + " request footprint", async (t) => {
    const { folder, restart } = await project(t);
    const inputs = [];
    const paths = Array.from({ length: rounds * width }, (_, i) => "note-" + i + ".txt");
    if (mode === "sim") {
      for (const path of paths) await writeFile(join(folder, path), path + "\n" + "observation ".repeat(128));
    }
    const fixture = await chat(t, (data) => {
      const policy = scope(data);
      if (policy) return policy;
      const index = inputs.length;
      const results = observations(data);
      inputs.push({
        tool_count: data.tools.length,
        tool_bytes: bytes(data.tools),
        system_bytes: bytes(data.messages.filter((row) => row.role === "system")),
        message_bytes: bytes(data.messages),
        summary_records: data.messages.filter((m) => JSON.stringify(m.content).includes("model_summary")).length,
      });
      if (mode === "standard") return answer("Ready.");
      if (index < rounds) {
        const reads = paths.slice(index * width, (index + 1) * width).map((path) => tool("read", { path }));
        const batch = reads[0];
        batch.choices[0].message.tool_calls = reads.flatMap((entry) => entry.choices[0].message.tool_calls);
        return batch;
      }
      if (index === rounds) {
        assert.deepEqual(results.map((r) => r.path), paths);
        return tool("search_tools", { query: "manage_context", load: true });
      }
      if (index === rounds + 1) return tool("manage_context", { action: "inspect" });
      if (index === rounds + 2) {
        const { revision, groups } = results.at(-1);
        const ids = groups.filter((entry) => entry.tools.length === width).map((entry) => entry.id);
        assert.equal(ids.length, rounds);
        return tool("manage_context", { revision, action: "summarize", groups: ids, summary });
      }
      assert.equal(index, rounds + 3);
      assert.ok(!results.some((r) => r.path));
      assert.ok(inputs[index].summary_records > 0);
      return answer("All notes accounted for.");
    });
    await restart(async (client) => {
      await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
      const id = await workspace(client, folder);
      const start = performance.now();
      const task = await begin(client, mode === "sim" ? "Compare the notes." : "Hello.", {
        workspace_id: id, harness_mode: mode, permission_level: "workspace_full",
      });
      const run = await result(client, task);
      const elapsed_ms = Math.round(performance.now() - start);
      fixture.check();
      assert.equal(run.status, "succeeded");
      assert.equal(inputs.length, mode === "sim" ? rounds + 4 : 1);
      if (mode === "sim") {
        const page = await client.get(sessionPath(task) + "/messages?limit=100");
        const logs = page.items.flatMap((m) => m.content_blocks);
        assert.equal(logs.filter((b) => b.type === "tool_result" && b.tool_name === "read").length, paths.length);
      }
      assert.equal(checkedRuntime().receiptHash, build.receiptHash);
      const contexts = await client.get(sessionPath(task) + "/contexts?limit=100");
      const history = contexts.items.flatMap((item) => item.diagnostics)
        .filter((entry) => entry.code === "working_context").map((entry) => entry.details);
      console.log(JSON.stringify({
        mode, elapsed_ms, source: build.sourceHash, requests: inputs.length,
        first: inputs[0], final: inputs.at(-1),
        total_message_bytes: inputs.reduce((sum, i) => sum + i.message_bytes, 0),
        total_tool_bytes: inputs.reduce((sum, i) => sum + i.tool_bytes, 0),
        projections_with_reuse: history.filter((view) => view.reused_groups > 0).length,
      }));
    });
  });
}
