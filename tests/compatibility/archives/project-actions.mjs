import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { board, views } from "../browser/journeys.mjs";
import { tool } from "../coordination/scenario.mjs";
import { digest } from "./inputs.mjs";

const { lumen } = JSON.parse(readFileSync(join(import.meta.dirname, "../browser/seals.json")));
const action = (name, args = {}) => ({ tool: "browser_" + name, arguments: args });
const click = (target) => action("click", { target });
const graph = (tasks, edges, duration) =>
  action("verify_expression", {
    function:
      "()=>[Number.parseInt(document.querySelector('#task-count').textContent,10)," +
      "Number.parseInt(document.querySelector('#connection-count').textContent,10)," +
      "Number.parseInt(document.querySelector('#critical-duration').textContent,10)]",
    expected: [tasks, edges, duration],
  });

function browserCase(view, key) {
  const { calls } = board(view);
  calls.push(
    action("select_option", { target: "#prerequisite-select", labels: ["Build"] }),
    action("select_option", { target: "#dependent-select", labels: ["Research"] }),
    click("#connect-form button[type=submit]"),
    graph(3, 2, 9),
    click('button[aria-label^="Edit Design"]'),
    action("type", { target: "#task-duration", text: "5" }),
    action("press_key", { key: "Enter" }),
    graph(3, 2, 11),
    click('button[aria-label^="Delete Design"]'),
    graph(2, 0, 4),
    action("press_key", { key: "Control+z" }),
    graph(3, 2, 11),
    action("press_key", { key: "Control+Shift+z" }),
    graph(2, 0, 4),
    click("#undo-btn"),
    graph(3, 2, 11),
  );
  const download_step = calls.length;
  const restored = action("verify_saved_json", { key, state: "restored" });
  calls.push(
    action("download", { target: "#export-btn" }),
    action("corrupt_saved_json", { key, download_step }),
    action("reload"),
    action("verify_saved_json", { key, state: "protected" }),
    click("#import-trigger"),
    action("upload", { target: "#import-file", download_step }),
    restored,
    action("reload"),
    restored,
  );
  return {
    name: "run_browser",
    args: {
      engine: "chromium",
      entry_mode: "file",
      entry_path: "index.html",
      input_paths: Object.keys(lumen).sort(),
      calls,
    },
  };
}

export function batchCases(project, { missingKeyboard = false } = {}) {
  const { title, files, program, argv, reference } = project;
  const input_paths = Object.keys(files).sort();
  const steps = [{ name: "run_validation", args: { program, argv, input_paths } }];
  if (title === "RillMetrics") {
    const script = reference ? "benchmark.js" : "benchmark.py";
    assert.ok(Object.hasOwn(files, script));
    steps.push({ name: "run_validation", args: { program, argv: [script], input_paths } });
  }
  if (title === "LumenBoard") {
    if (!reference) for (const [file, hash] of Object.entries(lumen)) assert.equal(digest(files[file]), hash);
    const keys = [...files["app.js"].matchAll(/(?:const|let)\s+KEY\s*=\s*["']([^"']+)["']/g)];
    assert.equal(keys.length, 1);
    for (const view of views) {
      const step = browserCase(view, keys[0][1]);
      if (missingKeyboard && view.viewport === "narrow") {
        assert.ok(reference, "A negative control cannot change a sealed run");
        const { calls } = step.args;
        for (const [index, target] of [
          [32, "#task-form button[type=submit]"],
          [36, "#undo-btn"],
          [38, "#redo-btn"],
        ]) {
          assert.equal(calls[index].tool, "browser_press_key");
          calls[index] = click(target);
        }
      }
      steps.push(step);
    }
  }
  return steps;
}

function testPath(method, files) {
  const module = method.split(".")[0] + ".py";
  if (Object.hasOwn(files, module)) return module;
  const matches = Object.keys(files).filter(
    (name) => name.includes(".test.") && ["'", '"'].some((q) => files[name].includes("test(" + q + method + q)),
  );
  assert.equal(matches.length, 1, "Test must resolve to one project file: " + method);
  return matches[0];
}

export function summary(project) {
  const { name, expected, files } = project;
  return (
    name +
    " in its workspace: " +
    expected +
    " tests passed. " +
    (project.reference ? "Checked " + project.summary + "." : project.summary) +
    " See README.md and " +
    (Object.keys(files).length - 1) +
    " other local files. Scope is limited to this isolated replay."
  );
}

const casesByClause = {
  AtlasPlanner: [
    ["contention", "ready_tasks"],
    ["cli_reads"],
    ["contention", "ready_tasks"],
    ["cli_reads", "contention"],
    ["unknown_dependency"],
    ["contention", "empty_plan"],
  ],
  MosaicJournal: [
    ["receipt_transfer", "valid_minimum"],
    ["batch_atomicity", "atomic_failure", "version_replay"],
    ["batch_atomicity"],
    ["two_concurrent"],
  ],
  RillMetrics: [
    ["cross_station", "finite_decimal", "closed_window"],
    ["watermark", "windows_are_half_open"],
    ["late_invalid", "timestamp_advances", "integer_and_string", "invalid_primitive"],
    ["generated_cross_station"],
  ],
};
const boardByClause = [
  [20, 21, 23, 24],
  [29, 33, 35, 37, 39, 41, 45, 48, 50],
  [33, 37, 39],
  [45, 48, 50],
];

function asserted(project, index, witnesses) {
  if (index < 3 || project.reference) return witnesses;
  const clause = index - 3;
  if (project.title === "LumenBoard") {
    const positions = boardByClause[clause] ?? [];
    return witnesses.filter(
      (w) => positions.includes(w.browser_step) || (clause === 1 && w.test_path === "tests/core.test.js"),
    );
  }
  if (project.title === "QuillQuery") return witnesses;
  const methods = casesByClause[project.title][clause] ?? [];
  return witnesses.filter((w) => methods.some((part) => w.test_name?.includes(part)));
}
const methods = {
  input_types: "test_json_input_preserves_numeric_primitive_types",
  entity_identity: "test_batch_atomicity_idempotency_and_payload_conflict",
  relationship_integrity: "test_receipt_transfer_persistence_and_version_replay",
  accepted_transition: "test_valid_minimum_then_following_transfer_succeeds",
  failure_recovery: "test_atomic_failure_then_valid_write_and_reopened_state",
};

function bindAliases(actual, claims, dependencies) {
  const key = (row) => JSON.stringify([row.process_id, row.browser_step, row.test_path, row.test_name]);
  const aliases = new Map();
  for (const run of actual) {
    for (const [label, source] of Object.entries(run.assertion_refs ?? {})) {
      aliases.set(key({ process_id: run.process_id, ...source }), label);
    }
  }
  for (const claim of claims) {
    const assertions = claim.scenario.assertions;
    claim.scenario.assertions = assertions.map((item) => {
      const label = aliases.get(key(item));
      assert.ok(label, "Every submitted assertion must have a witnessed reference.");
      return label;
    });
    const ids = new Set(assertions.map((item) => item.process_id));
    const inputs = actual.flatMap((run) => (ids.has(run.process_id) ? run.inputs : []));
    if (
      dependencies.every((file) => inputs.some((root) => root === "." || root === file || file.startsWith(root + "/")))
    ) {
      delete claim.process_ids;
    }
  }
}

// Use the original command order, not the order of records in the review
// packet. Each viewport has its own process and assertion identity.
function boardChecks(rule, witnesses, order) {
  const viewport = rule.viewport ?? "any";
  const positions =
    rule.kind === "keyboard" ? [33, 37, 39] : rule.kind === "backup_restore" ? [45, 48, 50] : boardByClause.flat();
  const processes = views.flatMap(({ viewport: name }, i) =>
    viewport === "any" || name === viewport ? [order[i + 1]] : [],
  );
  return witnesses.filter((w) => processes.includes(w.process_id) && positions.includes(w.browser_step));
}

export function reviewProject(project, packet, order = []) {
  const { files, title, expected } = project;
  const actual = packet.current_execution;
  const absent = (reason) => tool("report_missing_evidence", { reason });
  const suite = actual.find((row) => row.tests.length === expected);
  if (!suite || actual.length !== batchCases(project).length) return absent("Missing successful local assertions.");
  const witnesses = suite.tests.map((test_name) => ({
    process_id: suite.process_id,
    test_path: testPath(test_name, files),
    test_name,
  }));
  for (const run of actual)
    for (const browser_step of run.browser_steps) witnesses.push({ process_id: run.process_id, browser_step });
  if (title === "LumenBoard") {
    const pages = actual.filter((row) => row.browser_steps.length);
    if (
      pages.length !== 2 ||
      pages.some((page) => !boardByClause.flat().every((index) => page.browser_steps.includes(index)))
    ) {
      return absent("A viewport is missing its dependency, recovery or reload check.");
    }
  }
  const process_ids = actual.map((row) => row.process_id),
    dependency_paths = Object.keys(files).sort();
  if (!process_ids.every(Boolean) || new Set(process_ids).size !== actual.length)
    return absent("Expected distinct current processes.");
  const evidence = summary(project);
  const create = (subject, assertions) => ({
    requirement: subject.requirement,
    status: "passed",
    evidence_kind: "execution",
    evidence,
    dependency_paths,
    process_ids,
    scenario: {
      given: "An isolated project copy matching its input manifest.",
      when: "Run the automated suite through the registered entry point.",
      then: "The named assertions match their independent expected results.",
      observed: evidence,
      oracle: "Check each actual result against the isolated test's expected state.",
      assertions,
    },
  });
  const claims = [];
  for (const [index, part] of packet.assigned.entries()) {
    const selected = asserted(project, index, witnesses);
    if (!selected.length) return absent("Unobserved project requirement.");
    claims.push({ ...create(part, selected), source_passage_ids: [part.label], criterion_id: part.criterion_id });
  }
  for (const rule of packet.checks) {
    if (claims.some((c) => c.criterion_id === rule.id)) continue;
    const selected = title === "LumenBoard" ? boardChecks(rule, witnesses, order) : witnesses;
    if (!selected.length) return absent("Unobserved check for this viewport.");
    claims.push({ ...create(rule, selected), criterion_id: rule.id });
  }
  for (const rule of packet.coverage) {
    let selected = [];
    if (rule.id === "saved_backup_recovery" && title === "LumenBoard") {
      selected = boardChecks({ kind: "backup_restore" }, witnesses, order);
    } else if (title === "MosaicJournal" && Object.hasOwn(methods, rule.id)) {
      const method = methods[rule.id];
      selected = witnesses.filter((w) => w.test_name?.endsWith("." + method) || w.test_name === method);
    }
    if (!selected.length) return absent("Required check has no verified source.");
    claims.push({ ...create(rule, selected), coverage_id: rule.id });
  }
  if (title === "MosaicJournal" || title === "LumenBoard") bindAliases(actual, claims, dependency_paths);
  return tool("submit_verification", {
    status: "passed",
    summary: evidence,
    findings: [],
    dependency_paths,
    affected_paths: packet.changed_files,
    process_ids,
    acceptance_items: claims,
  });
}
