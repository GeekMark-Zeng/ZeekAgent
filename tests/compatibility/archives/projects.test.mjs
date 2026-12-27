import test from "node:test";
import assert from "node:assert/strict";
import { referenceProjects } from "./samples.mjs";
import { batchCases, reviewProject } from "./project-actions.mjs";
import { batched, projectFiles } from "./project-inputs.mjs";
import { projectModel } from "./projects.mjs";

test("unrelated project names cannot select a task or authorize a fixture write", () => {
  const source = referenceProjects();
  const model = projectModel(source, {});
  const [first, second] = Object.values(source.duties);
  const ask = (content, allowed = ["write_file"]) =>
    model({
      messages: [{ role: "user", content }],
      tools: allowed.map((name) => ({ function: { name } })),
    });
  assert.throws(() => ask("Unassigned request"));
  assert.throws(() => ask(first + "\n" + second));
  assert.throws(() => ask(first, ["read_file"]), /not offered/);
  const reply = ask(first).choices[0].message.tool_calls[0].function;
  assert.equal(reply.name, "write_file");
  const entry = JSON.parse(reply.arguments);
  assert.equal(entry.path, "README.md");
  assert.equal(entry.content, Object.values(source.projects)[0].files[entry.path]);
});

test("a report receipt ends its task without indexing another project operation", () => {
  const source = referenceProjects();
  const project = Object.values(source.projects)[0];
  const respond = projectModel(source, { completed: new Map() });
  const messages = [{ role: "user", content: source.duties[project.name] }];
  const append = (value) => messages.push({ role: "tool", content: JSON.stringify(value) });
  for (const file of Object.keys(project.files)) append({ path: file });
  append({ exit_code: 0, process_id: "isolated-suite" });
  const input = { messages, tools: [{ function: { name: "report_to_coordinator" } }] };
  const notice = respond(input).choices[0].message.tool_calls[0].function;
  assert.equal(notice.name, "report_to_coordinator");
  append({ kind: "result" });
  const final = respond(input).choices[0].message;
  assert.equal(final.content, JSON.parse(notice.arguments).summary);
  assert.equal(final.tool_calls, undefined);
});

test("the five generated projects have one real suite apiece and exactly eight checks", () => {
  const source = referenceProjects();
  assert.equal(Object.keys(source.projects).length, 5);
  const jobs = Object.values(source.projects);
  assert.equal(
    jobs.reduce((n, p) => n + Object.keys(p.files).length, 0),
    24,
  );
  assert.equal(
    jobs.reduce((n, p) => n + p.expected, 0),
    37,
  );
  assert.equal(jobs.flatMap((p) => batchCases(p)).length, 8);
});
test("recovery requires a real download, protected reload, upload and second reload in both browser cases", () => {
  const source = referenceProjects();
  const graph = Object.values(source.projects).find((p) => p.name.startsWith("LumenBoard-"));
  for (const step of batchCases(graph).slice(1)) {
    const { calls } = step.args;
    assert.equal(calls.length, 51);
    const steps = [42, 43, 44, 45, 46, 47, 48, 49, 50].map((n) => calls[n].tool.slice(8));
    assert.deepEqual(steps, [
      "download",
      "corrupt_saved_json",
      "reload",
      "verify_saved_json",
      "click",
      "upload",
      "verify_saved_json",
      "reload",
      "verify_saved_json",
    ]);
    assert.equal(calls[43].arguments.download_step, 42);
    assert.equal(calls[47].arguments.download_step, 42);
  }
});
test("a project without its assertion process is explicitly left unverified", () => {
  const item = Object.values(referenceProjects().projects)[0];
  const result = reviewProject(item, { current_execution: [] });
  assert.equal(result.choices[0].message.tool_calls[0].function.name, "report_missing_evidence");
});
test("an external project cannot impersonate a sealed batch", () => {
  assert.throws(() => projectFiles(process.cwd()), /under .dev/);
  assert.throws(() => batched("not a signed request", {}));
});

function assertions(project) {
  const sources = Object.entries(project.files)
    .filter(([path]) => path.includes(".test."))
    .flatMap(([test_path, source]) =>
      [...source.matchAll(/test\("([^"]+)"/g)].map((m) => ({ test_path, test_name: m[1] })),
    );
  assert.equal(sources.length, project.expected);
  return {
    process_id: "suite",
    tests: sources.map((r) => r.test_name),
    browser_steps: [],
    inputs: Object.keys(project.files),
    assertion_refs: Object.fromEntries(sources.map((source, n) => ["E" + String(n).padStart(12, "0"), source])),
  };
}
test("the final saved state is required separately on both viewports", () => {
  const board = referenceProjects().projects["LumenBoard-0001"];
  const complete = [20, 21, 23, 24, 29, 33, 35, 37, 39, 41, 45, 48, 50];
  const page = (process_id, browser_steps) => ({ process_id, browser_steps, tests: [] });
  const current_execution = [assertions(board), page("desktop", complete), page("narrow", complete.slice(0, -1))];
  const result = reviewProject(board, { current_execution });
  assert.equal(result.choices[0].message.tool_calls[0].function.name, "report_missing_evidence");
});

test("the journal links each numeric, identity and recovery requirement to a distinct executed method", () => {
  const project = referenceProjects().projects["MosaicJournal-0001"];
  const suite = assertions(project);
  const dimensions = [
    "input_types",
    "entity_identity",
    "relationship_integrity",
    "accepted_transition",
    "failure_recovery",
  ];
  const receipt = reviewProject(project, {
    current_execution: [suite],
    assigned: [{ label: "p1", criterion_id: "C1-108ae91c237f", requirement: project.summary }],
    checks: [],
    coverage: dimensions.map((id) => ({ id, requirement: id })),
    changed_files: Object.keys(project.files),
  });
  const call = receipt.choices[0].message.tool_calls[0].function;
  assert.equal(call.name, "submit_verification");
  const [original, ...items] = JSON.parse(call.arguments).acceptance_items;
  assert.deepEqual(original.source_passage_ids, ["p1"]);
  assert.equal(original.criterion_id, "C1-108ae91c237f");
  assert.deepEqual(
    items.map((item) => item.coverage_id),
    dimensions,
  );
  const ids = items.flatMap((item) => item.scenario.assertions);
  assert.equal(ids.length, 5);
  assert.equal(new Set(ids).size, 5);
  assert.ok(ids.every((id) => suite.assertion_refs[id].test_name.startsWith("test_")));
});

test("the missing keyboard control changes only three narrow actions and preserves every assertion", () => {
  const item = referenceProjects().projects["LumenBoard-0001"];
  const regular = batchCases(item);
  const control = batchCases(item, { missingKeyboard: true });
  assert.deepEqual(control.slice(0, 2), regular.slice(0, 2));
  const before = regular[2].args.calls,
    after = control[2].args.calls;
  assert.equal(after.length, before.length);
  const changed = before.flatMap((_, i) => (before[i].tool === after[i].tool ? [] : [i]));
  assert.deepEqual(changed, [32, 36, 38]);
  for (const i of changed) {
    assert.equal(before[i].tool, "browser_press_key");
    assert.equal(after[i].tool, "browser_click");
  }
  assert.deepEqual(
    after.filter((_, i) => !changed.includes(i)),
    before.filter((_, i) => !changed.includes(i)),
  );
});

test("desktop and narrow assertions stay separate even if the reviewer receives receipts in reverse order", () => {
  const project = referenceProjects().projects["LumenBoard-0001"];
  const suite = assertions(project);
  const page = (process_id, offset) => {
    const steps = [20, 21, 23, 24, 29, 33, 35, 37, 39, 41, 45, 48, 50];
    return {
      process_id,
      tests: [],
      browser_steps: steps,
      inputs: ["index.html", "app.js", "core.js", "styles.css"],
      assertion_refs: Object.fromEntries(
        steps.map((browser_step) => ["E" + String(offset + browser_step).padStart(12, "0"), { browser_step }]),
      ),
    };
  };
  const checks = ["desktop", "narrow"].flatMap((viewport) =>
    ["keyboard", "backup_restore"].map((kind) => ({ id: viewport + "-" + kind, kind, viewport, requirement: kind })),
  );
  const packet = {
    current_execution: [page("small", 200), suite, page("large", 100)],
    assigned: [],
    checks,
    coverage: [{ id: "saved_backup_recovery", requirement: "Restore a recorded backup." }],
    changed_files: Object.keys(project.files),
  };
  const result = reviewProject(project, packet, ["suite", "large", "small"]);
  const call = result.choices[0].message.tool_calls[0].function;
  const claims = JSON.parse(call.arguments).acceptance_items;
  const positions = (claim) => claim.scenario.assertions.map((id) => Number(id.slice(1))).sort((a, b) => a - b);
  assert.deepEqual(positions(claims[0]), [133, 137, 139]);
  assert.deepEqual(positions(claims[1]), [145, 148, 150]);
  assert.deepEqual(positions(claims[2]), [233, 237, 239]);
  assert.deepEqual(positions(claims[3]), [245, 248, 250]);
  assert.deepEqual(positions(claims[4]), [145, 148, 150, 245, 248, 250]);
});
