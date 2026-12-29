import assert from "node:assert/strict";
import test from "node:test";
import { answer, observations, reviewing, scope, tool } from "../coordination/scenario.mjs";
import { begin, chat, configure, model, project, result, workspace } from "../providers/service.mjs";

const source = `const input = JSON.parse(process.argv[2]);
console.log(JSON.stringify({valid: Number.isSafeInteger(input.units)}));\n`;

for (const mode of ["standard", "sim"]) {
  test(`${mode} exposes an optional numeric probe only on a verified write to the CLI`, async (t) => {
    const { restart, folder } = await project(t);
    let wrote = false;
    let receipt;
    const fixture = await chat(t, data => {
      const query = scope(data);
      if (query) return query;
      if (reviewing(data)) return tool("report_missing_evidence", { reason: "No assertions." });
      const seen = observations(data);
      if (!seen.length && !wrote) {
        wrote = true;
        return tool(mode === "sim" ? "write" : "write_file", { path: "parse.mjs", content: source });
      }
      receipt ??= seen.at(-1);
      return answer("Created the command.");
    });
    await restart(async client => {
      await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
      const submitted = await begin(client, "Write a Node CLI in parse.mjs that validates integer units.", {
        workspace_id: await workspace(client, folder), permission_level: "workspace_full", harness_mode: mode,
      });
      const run = await result(client, submitted);
      fixture.check();
      assert.equal(receipt?.status, "created");
      assert.equal(receipt.input_probes?.[0].kind, "precision_loss");
      assert.equal(receipt.input_probes[0].line, 1);
      assert.equal(!!receipt.revision_ref, mode === "sim");
      if (mode === "sim") assert.equal(run.status, "succeeded", run.reason);
    });
  });
}

test("review advice follows the verifier's own read and cannot close an untested requirement", async (t) => {
  const { restart, folder } = await project(t);
  const path = "parse.mjs";
  let verifiedRead = false;
  const fixture = await chat(t, data => {
    const query = scope(data);
    if (query) return query;
    const seen = observations(data);
    if (!reviewing(data)) {
      if (!seen.length) return tool("write_file", { path, content: source });
      return answer("Created the command.");
    }
    if (!seen.length) {
      assert.ok(!JSON.stringify(data.messages).includes("precision_loss"));
      return tool("read_file", { path });
    }
    const read = seen.at(-1);
    assert.equal(read.path, path);
    assert.equal(read.text, source);
    assert.equal(read.input_probes?.[0]?.kind, "precision_loss");
    assert.equal(read.revision_ref, undefined);
    verifiedRead = true;
    return tool("report_missing_evidence", { reason: "No actual CLI checks were made." });
  });
  await restart(async client => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const submitted = await begin(client, "Build parse.mjs and test that the Node CLI rejects invalid integers.", {
      workspace_id: await workspace(client, folder), permission_level: "workspace_full",
      harness_mode: "standard", verification_strategy: "standard",
    });
    const run = await result(client, submitted);
    fixture.check();
    assert.ok(verifiedRead);
    assert.notEqual(run.status, "succeeded");
  });
});
