import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import {
  answer,
  body,
  names,
  observations,
  reviewing,
  schema,
  scope,
  tool,
} from "../coordination/scenario.mjs";
import {
  begin,
  chat,
  configure,
  model,
  project,
  result,
  sessionPath,
  workspace,
} from "../providers/service.mjs";

const source = `export function record(state, id, units) {
  if (!Number.isSafeInteger(units) || units < 1 || state[id]) return false;
  state[id] = units;
  return true;
}
export function total(state) { return Object.values(state).reduce((a, b) => a + b, 0); }
`;
const identity = `test("entity_identity", () => {
  const s = {A:2}; assert.equal(record(s,"A",3),false); assert.deepEqual(s,{A:2});
});
`;
const shared = `import test from "node:test";
import assert from "node:assert/strict";
import { record, total } from "./ledger.mjs";
test("input_types", () => { assert.equal(record({}, "A", "1"), false); });
test("invalid_units", () => { assert.equal(record({}, "A", -1), false); });
test("relationship_integrity", () => {
  const s = {A:2}; record(s,"B",3); assert.equal(total(s),5);
});
test("accepted_transition", () => {
  const s = {}; assert.ok(record(s,"A",1)); assert.equal(total(s),1);
});
test("failure_recovery", () => {
  const s = {}; assert.equal(record(s,"A",0),false); assert.deepEqual(s,{});
  assert.ok(record(s,"A",2)); assert.equal(record(s,"A",3),false);
  assert.deepEqual(JSON.parse(JSON.stringify(s)),{A:2});
});
`;
const composition = `test("independent_composition", () => {
  const s = {};
  assert.ok(record(s,"A",2)); assert.equal(record(s,"A",3),false);
  assert.ok(record(s,"B",5)); assert.deepEqual(s,{A:2,B:5}); assert.equal(total(s),7);
});
`;
const files = ["ledger.mjs", "test.mjs"];
const forecast = {
  given: "An empty ledger",
  operations: ["record A with 2 units", "retry A with 3", "record B with 5"],
  expected: "A: 2 and B: 5, total 7. The duplicate is refused.",
};
const run = () =>
  tool("run_validation", {
    program: "node",
    argv: ["--test", "test.mjs"],
    input_paths: files,
  });

function submit(plan, proof, gap, omitReference) {
  const refs = new Map(
    Object.entries(proof.assertion_refs).map(([key, row]) => [
      row.test_name,
      key,
    ]),
  );
  const passed = refs.has(gap);
  const status = passed ? "passed" : "blocked";
  const checked = { dependency_paths: files, process_ids: [proof.process_id] };
  const evidence =
    "Invalid entries were rejected and accepted entries contributed to the total.";
  const claim = (requirement, methods) => ({
    ...checked,
    requirement,
    status: "passed",
    evidence_kind: "execution",
    evidence,
    scenario: {
      given: "A fresh ledger.",
      when: "Record valid and invalid quantities.",
      then: "Only valid entries count.",
      oracle: "Add the distinct accepted quantities by hand.",
      observed: evidence,
      assertions: methods.map((name) => {
        assert.ok(refs.has(name), name);
        return refs.get(name);
      }),
    },
  });
  const claims = plan.assigned.map(({ label, criterion_id, requirement }) => ({
    ...claim(requirement, ["invalid_units", "accepted_transition"]),
    criterion_id,
    source_passage_ids: [label],
  }));
  for (const { id, requirement } of plan.checks)
    if (!claims.some((c) => c.criterion_id === id)) {
      claims.push({
        ...claim(requirement, ["invalid_units", "accepted_transition"]),
        criterion_id: id,
      });
    }
  for (const { id, requirement } of plan.coverage) {
    if (id === gap && !passed) {
      claims.push({
        ...checked,
        coverage_id: id,
        requirement,
        status,
        ...(id === "entity_identity" && !omitReference && {
          scenario: claim(requirement, ["failure_recovery"]).scenario,
        }),
        evidence:
          "Reviewer-only note: this check needs its own independent assertion.",
      });
    } else {
      claims.push({ ...claim(requirement, [id]), coverage_id: id });
    }
  }
  return tool("submit_verification", {
    ...checked,
    status,
    summary: evidence,
    findings: [],
    affected_paths: plan.changed_files,
    acceptance_items: claims,
  });
}

test("a custom script gets one chance to register its tests before the first Goal review", async (t) => {
  const { folder, restart } = await project(t);
  await writeFile(join(folder, "ledger.mjs"), source);
  const suite = shared + identity + composition;
  const script = suite.replace(
    'import test from "node:test";',
    'const test = (name, f) => { f(); console.log("PASS", name); };',
  );
  const digest = "sha256:" + createHash("sha256").update(script).digest("hex");
  const trace = [];
  const dev = [
    tool("write_file", { path: "test.mjs", content: script }),
    tool("run_validation", { program: "node", argv: ["test.mjs"], input_paths: files }),
    answer("The direct script passed."),
    tool("edit_file", {
      path: "test.mjs",
      expected_digest: digest,
      edits: [{ old_text: script, new_text: suite }],
    }),
    run(),
    answer("All seven registered tests passed."),
  ];
  const fixture = await chat(t, (data) => {
    const constraint = scope(data);
    if (constraint) return constraint;
    if (names(data).has("record_expected_case")) {
      trace.push("derive");
      return tool("record_expected_case", forecast);
    }
    const seen = observations(data);
    if (reviewing(data)) {
      trace.push("inspect");
      if (!seen.length) return run();
      const proof = seen.at(-1).verification;
      assert.equal(proof.tests.length, 7);
      return submit(body(data.messages[1]), proof, "independent_composition");
    }
    if (dev.length === 3) {
      trace.push("prepare");
      const latest = seen.at(-1);
      assert.equal(latest.exit_code, 0);
      assert.equal(latest.stdout.match(/PASS /g).length, 7);
      assert.match(JSON.stringify(data.messages), /fewer distinct named checks/);
    }
    assert.ok(dev.length, "unexpected extra developer turn");
    return dev.shift();
  });
  await restart(async (client) => {
    await configure(client, fixture.endpoint, { model_profiles: [model("fixture", { tool_calling: true })] });
    const task = await begin(
      client,
      "Write automated tests in test.mjs for the ledger.mjs database import. Run tests for valid and invalid quantities and verify the totals.",
      {
        workspace_id: await workspace(client, folder),
        permission_level: "workspace_full",
        harness_mode: "standard",
        verification_strategy: "goal",
      },
    );
    const completed = await result(client, task);
    fixture.check();
    assert.equal(completed.status, "succeeded", completed.reason);
    assert.deepEqual(trace, ["prepare", "derive", "inspect", "inspect"]);
    assert.equal(await readFile(join(folder, "test.mjs"), "utf8"), suite);
  });
});

for (const [gap, present, extra, selection] of [
  ["independent_composition", identity, composition],
  ["entity_identity", composition, identity],
  ["entity_identity", composition, identity, "failure_recovery"],
  ["entity_identity", composition, identity, "not_offered"],
]) {
  const scenario = selection ? ` resolves a missing reference with ${selection}` : " runs only its bound suite";
  test(`a Goal supplement for ${gap}${scenario}`, async (t) => {
    const suite = shared + present;
    let assigned;
    const digest = "sha256:" + createHash("sha256").update(suite).digest("hex");
    const { folder, restart } = await project(t);
    await writeFile(join(folder, "ledger.mjs"), source);
    const trace = [];
    const respond = (name, value) => {
      trace.push(name);
      return value;
    };
    let developer = 0;
    const fixture = await chat(t, (data) => {
      assert.ok(trace.length < 15, "unexpected repeated execution");
      const constraint = scope(data);
      if (constraint) return constraint;
      if (names(data).has("record_expected_case")) {
        assert.deepEqual([...names(data)], ["record_expected_case"]);
        const contract = body(data.messages[1]);
        assert.match(JSON.stringify(contract), /ledger\.mjs database import/);
        assert.deepEqual(Object.keys(contract).sort(), ["assignment", "requirement"]);
        assert.doesNotMatch(JSON.stringify(data.messages), /invalid_units|failure_recovery|current_execution/);
        return respond("derive", tool("record_expected_case", forecast));
      }
      if (names(data).has("identify_shared_check")) {
        assert.ok(selection, "a complete submission should never need an extra call");
        assert.deepEqual([...names(data)], ["identify_shared_check"]);
        const options = body(data.messages[1]);
        assert.equal(options.missing, gap);
        assert.equal(options.verified.failure_recovery, "failure_recovery");
        assert.equal(options.verified[gap], undefined);
        return respond("identify", tool("identify_shared_check", { source: selection }));
      }
      if (reviewing(data)) {
        assert.deepEqual(body(data.messages[1]).pre_inspection_case, forecast);
        const results = observations(data);
        if (!results.length) return respond("review run", run());
        const proof = results.at(-1).verification;
        assert.ok(proof, JSON.stringify(results.at(-1)).slice(0, 340));
        const plan = body(data.messages[1]);
        assigned = plan.coverage.find((row) => row.id === gap).requirement;
        return respond(
          "review " + proof.tests.length,
          submit(plan, proof, gap, selection),
        );
      }
      switch (++developer) {
        case 1:
          return respond(
            "write",
            tool("write_file", { path: "test.mjs", content: suite }),
          );
        case 2:
          return respond("suite", run());
        case 3:
          return respond("first", answer("The release checks executed."));
        case 4: {
          const context = data.messages
            .map((row) =>
              typeof row.content === "string"
                ? row.content
                : row.content?.[0]?.text,
            )
            .join("\n");
          for (const [key, value] of Object.entries({
            path: "test.mjs",
            digest,
            coverage_id: gap,
            requirement: assigned,
          })) {
            assert.ok(
              context.includes(
                JSON.stringify(key) + ":" + JSON.stringify(value),
              ),
              key,
            );
          }
          assert.ok(!context.includes("Reviewer-only note"));
          assert.equal(names(data).has("write_file"), false);
          assert.equal(names(data).has("edit_file"), true);
          return respond(
            "add",
            tool("edit_file", {
              path: "test.mjs",
              expected_digest: digest,
              edits: [{ old_text: suite, new_text: suite + "\n" + extra }],
            }),
          );
        }
        case 5:
          return respond("suite", run());
        default:
          return respond(
            "last",
            answer("The updated suite now has seven checks."),
          );
      }
    });
    await restart(async (client) => {
      await configure(client, fixture.endpoint, {
        model_profiles: [model("fixture", { tool_calling: true })],
      });
      const task = await begin(
        client,
        "Write automated tests in test.mjs for the ledger.mjs database import. Run tests for valid and invalid quantities and verify the totals.",
        {
          workspace_id: await workspace(client, folder),
          permission_level: "workspace_full",
          harness_mode: "standard",
          verification_strategy: "goal",
        },
      );
      const completed = await result(client, task);
      fixture.check();
      if (selection === "not_offered") {
        assert.deepEqual(trace, ["write", "suite", "first", "derive", "review run", "review 6", "identify"]);
        assert.equal(completed.status, "failed");
        const history = sessionPath(task) + "/checkpoints";
        const saved = (await client.get(history)).items.find(row => row.outcome_counts?.blocked);
        assert.ok(saved);
        const path = history + "/" + saved.checkpoint_ref.checkpoint_id + "?run_id=" + completed.id + "&section=blocked";
        const legacy = schema("CheckpointDetails", await client.get(path));
        assert.ok(legacy.items.every(item => !Object.hasOwn(item, "reasons")));
        const details = schema("CheckpointDetails", await client.get(path + "&include_reasons=true"));
        const row = details.items.find(item => item.requirement === assigned);
        assert.ok(row?.reasons?.length, "expected a recorded service reason, separate from the original evidence");
        assert.equal(row.evidence, legacy.items.find(item => item.requirement === assigned).evidence);
        assert.ok(row.reasons.every(reason => !reason.includes("Reviewer-only note")));
        assert.equal(await readFile(join(folder, "test.mjs"), "utf8"), suite);
        return;
      }
      assert.deepEqual(trace, [
        "write",
        "suite",
        "first",
        "derive",
        "review run",
        "review 6",
        ...(selection ? ["identify"] : []),
        "add",
        "suite",
        "last",
        "derive",
        "review run",
        "review 7",
      ]);
      assert.equal(completed.status, "succeeded", completed.reason);
      assert.equal(await readFile(join(folder, "ledger.mjs"), "utf8"), source);
      assert.equal(
        await readFile(join(folder, "test.mjs"), "utf8"),
        suite + "\n" + extra,
      );
    });
  });
}
