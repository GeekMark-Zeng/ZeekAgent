import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { handoffModel, serviceInputs, requests, mount, pageOnly } from "./handoff.mjs";
import { temporary } from "../archives/lab.mjs";

test("an unapproved service fails before a fixture can start a worker", async () => {
  await temporary((root) => {
    const directory = join(root, "inputs");
    mkdirSync(directory);
    writeFileSync(join(directory, "ledger.py"), Buffer.alloc(0));
    assert.throws(() => serviceInputs(directory), /digest/i);
  });
});

test("the two supported mount selections require a complete save, reload and reopen", () => {
  for (const useDefault of [false, true]) {
    const scenario = mount("fixture", useDefault, "Verify local page.");
    assert.equal(scenario.entry_mode, "http");
    assert.equal(scenario.service.handoff_id, "fixture");
    assert.equal(scenario.service.mount, useDefault ? undefined : "/api");
    assert.deepEqual(
      scenario.calls.map((c) => c.tool),
      [
        "browser_click",
        "browser_verify_text_visible",
        "browser_reload",
        "browser_click",
        "browser_verify_text_visible",
        "browser_take_screenshot",
      ],
    );
    assert.equal(scenario.calls[1].requirement, "Verify local page.");
    assert.equal(scenario.calls[4].requirement, requests("Producer", "Recipient")[2]);
  }
});

test("the joint claim cannot be submitted from a saved-only receipt", () => {
  const clauses = requests("Producer", "Recipient");
  const response = handoffModel("Producer", "Recipient", Buffer.alloc(0), false);
  const packet = {
    assigned: clauses.slice(1).map((requirement, i) => ({ label: "p" + (i + 1), requirement })),
    current_execution: [
      { process_id: "check", inputs: ["index.html", "service.py", "adapter.js"], browser_steps: [1] },
    ],
  };
  const call = () =>
    response({
      messages: [
        { role: "system", content: "independent read-only verifier" },
        { role: "user", content: JSON.stringify(packet) },
      ],
      tools: [{ function: { name: "submit_verification" } }, { function: { name: "report_missing_evidence" } }],
    }).choices[0].message.tool_calls[0].function;
  assert.equal(call().name, "report_missing_evidence");
  packet.current_execution[0].browser_steps.push(4);
  const verified = call();
  assert.equal(verified.name, "submit_verification");
  const assigned = JSON.parse(verified.arguments).acceptance_items;
  assert.deepEqual(
    assigned.map((row) => row.scenario.assertions[0]),
    [
      { process_id: "check", browser_step: 1 },
      { process_id: "check", browser_step: 4 },
    ],
  );
  assert.deepEqual(
    assigned.map((row) => row.source_passage_ids),
    [["p1"], ["p2"]],
  );
});

test("the local control reproduces the rendered result without mounting a service", () => {
  const second = requests("Source", "Sink")[1];
  const local = pageOnly(second);
  assert.equal(local.entry_mode, "file");
  assert.ok(!Object.hasOwn(local, "service"));
  assert.deepEqual(local.input_paths, ["index.html", "adapter.js"]);
  assert.deepEqual(local.calls, mount("fixture", false, second).calls);
});
