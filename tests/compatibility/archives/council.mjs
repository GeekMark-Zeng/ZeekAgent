// Opt-in replay of seven independent read-only audits and one release decision.
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { parseArgs } from "node:util";
import {
  answer,
  body,
  decisions,
  names,
  outcomes,
  planning,
  reviewing,
  row,
  schema,
  scope,
  system,
  tool,
  updates,
  wait,
} from "../coordination/scenario.mjs";
import { dispatch, parallelism, readRun } from "./cohort.mjs";
import { analyze, evidenceSet, label, prepareCouncil, tags } from "./council-inputs.mjs";
import { controlled, results } from "./lab.mjs";

const recommendation = "Hold release. Recovery, retention, money handling, reliability and rollout all have blockers.";
const priorities = [
  ["Preserve recovery data and stop the unsafe retention rule.", ["Restore", "Retention"]],
  [
    "Reconcile signed totals, migrate without truncation and make exports unambiguous.",
    ["Data", "Migration", "Export"],
  ],
  ["Meet latency and error targets before a staged rollout with a rollback procedure.", ["Metrics", "Ops"]],
];

function decision(input, state, verify) {
  const request = body(input.messages.at(-1));
  const channel = row({ items: input.tools });
  assert.equal(channel.type, "function");
  assert.equal(channel.function.name, verify ? "SynthesisReview" : "HyperSynthesisAdvice");
  assert.equal(channel.function.parameters.additionalProperties, false);
  assert.equal(request.requirements.length, 1);
  assert.ok(state.instruction.includes(request.requirements[0]));
  const refs = new Map();
  for (const report of request.reports) {
    const tag = report.workspace_name.replace(/^HA29-/, "");
    assert.equal(report.summary, state.review[tag]);
    assert.equal(report.execution.permission_level, "workspace_readonly");
    assert.ok(report.passages.length > 0 && report.passages.every((p) => report.summary.includes(p.text)));
    refs.set(
      tag,
      report.passages.map((p) => ({ source_number: report.number, passage_number: p.number })),
    );
  }
  assert.deepEqual(new Set(refs.keys()), new Set(tags));
  const citations = [...refs.values()].flat();
  const next_steps = priorities.map(([text]) => text);
  if (!verify)
    return answer({
      status: "answered",
      summary: recommendation,
      next_steps,
      citations,
      source_numbers: [...refs.values()].map((a) => a[0].source_number).sort((a, b) => a - b),
    });
  assert.deepEqual(
    request.claims,
    [recommendation, ...next_steps].map((text, i) => ({ number: i + 1, text })),
  );
  const support = [
    { claim_number: 1, citations },
    ...priorities.map(([, sources], i) => ({
      claim_number: i + 2,
      citations: sources.flatMap((tag) => refs.get(tag).map((c) => ({ ...c }))),
    })),
  ];
  if (state.mode === "wrong-passage") support.at(-1).citations[0].passage_number = 99;
  return answer({
    supported: true,
    assessment: "The proposed release order follows all seven read-only reviews.",
    support,
  });
}

function respond(state, input) {
  const key = system(input);
  if (key.includes("HyperSynthesisAdvice") || key.includes("SynthesisReview")) {
    const review = key.includes("SynthesisReview");
    state.events.push(review ? "check" : "draft");
    return decision(input, state, review);
  }
  if (planning(input)) {
    state.events.push("plan");
    return answer({
      summary: "Review seven release gates",
      proposals: tags.map((tag) => ({
        outcome: "Audit " + label(tag),
        workspace_reference: state.folders[tag].replaceAll("\\", "/"),
      })),
      dependencies: [],
      source_assignments: tags.map((tag, i) => ({ quote: state.tasks[tag], owner_index: i, participant_indices: [i] })),
    });
  }
  const selection = scope(input);
  if (selection) {
    state.events.push("scope");
    return selection;
  }
  const tools = names(input);
  for (const denied of ["write_file", "edit_file", "delete_file", "run_shell", "write", "edit"])
    assert.ok(!tools.has(denied));
  const context = JSON.stringify(input.messages);
  const tag = row({ items: tags.filter((tag) => context.includes(label(tag))) });
  const phase = reviewing(input) ? "review" : "main";
  state.events.push(phase);
  const seen = results(input),
    files = Object.keys(state.files[tag]);
  if (seen.length < files.length) {
    const path = files[seen.length],
      id = [phase, tag, path].join("/");
    assert.ok(!state.reads.has(id), "Duplicated document read: " + id);
    state.reads.add(id);
    return tool("read_file", { path });
  }
  const pages = Object.fromEntries(seen.slice(0, files.length).map((page) => [page.path, page.text]));
  const finding = analyze(tag, pages);
  state[phase][tag] = finding;
  if (phase === "review") {
    const part = row({ items: decisions(input) });
    assert.equal(part.requirement, state.tasks[tag]);
    return tool("submit_verification", {
      observations: [
        {
          criterion_id: part.criterion_id,
          finding,
          citations: Object.entries(pages).map(([path, text]) => ({
            path,
            quote: text.replace(/^[\r\n]+|[\r\n]+$/g, ""),
            start_line: 1,
          })),
        },
      ],
    });
  }
  if (seen.length === files.length) {
    state.results++;
    return tool("report_to_coordinator", { kind: "result", summary: finding });
  }
  return answer(finding);
}

async function localEvidence(client, state) {
  const samples = [],
    reviewers = new Set();
  for (const tag of tags) {
    const url = state.urls[tag];
    const sample = await readRun(client, url, "workspace_readonly");
    samples.push(sample);
    const { run, invocations, report } = sample;
    const independent = row({
      items: invocations.items.filter(
        (v) => v.kind === "command_check" && v.agent_ref === "zeekagent:independent-review",
      ),
    });
    reviewers.add(independent.id);
    const citations = JSON.stringify(report.acceptance_items);
    for (const name of Object.keys(state.files[tag])) {
      assert.ok(citations.includes(name + ":1"), "Missing source line: " + name);
      for (const role of ["main", "review"]) assert.ok(state.reads.has([role, tag, name].join("/")));
    }
    const history = await client.get(url + "/reports");
    const result = row({ items: history.items.filter((r) => r.kind === "result") });
    assert.equal(result.run_id, run.id);
    assert.equal(result.summary, state.main[tag]);
    assert.equal(result.summary, state.review[tag]);
  }
  assert.equal(reviewers.size, 7);
  assert.equal(state.reads.size, 38);
  assert.equal(state.results, 7);
  const checks = schema("HyperRequirementPage", await client.get(state.path + "/requirements"));
  const accepted = checks.items.filter((r) => r.state === "local_verified");
  assert.equal(accepted.length, 7);
  assert.deepEqual(new Set(accepted.map((r) => r.text)), new Set(Object.values(state.tasks)));
  state.unchanged();
  return samples;
}
function count(page) {
  const result = {};
  for (const item of page.items) result[item.state] = (result[item.state] ?? 0) + 1;
  return result;
}
async function verifyPublication(client, state, current) {
  const delivery = current.completion;
  assert.equal(delivery.outcome_count, 8);
  const latest = async () => schema("HyperDeliveryOutcomePage", await client.get(outcomes(state.path, delivery.id)));
  const official = await latest();
  assert.deepEqual(count(official), { local_verified: 7, coordinator_verified: 1 });
  const summary = official.items.find((item) => item.state === "coordinator_verified").synthesis;
  assert.deepEqual(delivery.synthesis, summary);
  assert.equal(summary.status, "verified");
  assert.deepEqual(
    summary.next_steps,
    priorities.map(([text]) => text),
  );
  assert.equal(summary.summary, recommendation);
  const bound = new Map();
  for (const { source, quote, claim_numbers } of summary.citations) {
    const tag = source.workspace_name.replace(/^HA29-/, "");
    assert.ok(state.review[tag].includes(quote));
    assert.equal(source.task_id, state.urls[tag].split("/").at(-1));
    assert.equal(source.workspace_id, state.ids[tag]);
    assert.equal(source.generation, 1);
    assert.ok(claim_numbers.includes(1) && claim_numbers.length === 2);
    bound.set(tag, source.id);
  }
  assert.equal(new Set(bound.values()).size, 7);
  const notices = (kind) => updates(client, current.id, kind, false);
  assert.equal((await notices("workspace_report")).length, 7);
  assert.equal((await notices("final")).length, 1);
  const before = [...state.events];
  await client.patch("/workspaces/" + state.ids.Restore, { archived: true });
  const after = await latest();
  assert.deepEqual(count(after), { local_verified: 6, evidence_stale: 1, review_required: 1 });
  const stale = after.items.find((r) => r.state === "evidence_stale");
  assert.equal(stale.requirement, state.tasks.Restore);
  assert.ok(!stale.reply && after.items.every((r) => !r.synthesis));
  const view = await client.get(state.path);
  assert.equal(view.closure, "open");
  assert.ok(!view.completion && view.version > current.version && !view.synthesis?.summary);
  assert.ok(!(await client.get(state.path + "/inputs")).items[0].completions?.length);
  const withdrawn = row({ items: await notices("final") });
  assert.equal(withdrawn.state, "unavailable");
  assert.ok(!withdrawn.source);
  assert.deepEqual(state.events, before);
  state.unchanged();
}

async function replay(approved, mode) {
  const state = { mode, main: {}, review: {}, events: [], reads: new Set(), results: 0 };
  const result = await controlled(
    async (root) => {
      Object.assign(state, await prepareCouncil(root, approved));
      return (input) => respond(state, input);
    },
    async (client, { endpoint, check }) => {
      const lines = Object.values(state.tasks);
      if (mode !== "local-only") lines.unshift(state.instruction);
      Object.assign(state, await dispatch(client, endpoint, state.folders, lines.join("\n"), { readonly: true }));
      const samples = await localEvidence(client, state);
      const current = await wait(
        client,
        state.path,
        (goal) => goal.closure === "completed" || goal.synthesis?.status === "blocked",
      );
      check();
      const verified = { mode, source: approved ? "archive-rebased" : "reference", local: 7, reads: state.reads.size };
      if (mode !== "local-only") assert.deepEqual(state.events.slice(-2), ["draft", "check"]);
      if (mode === "wrong-passage") {
        assert.equal(current.closure, "open");
        assert.equal(current.synthesis.status, "blocked");
        assert.ok(!current.completion && !current.synthesis.summary);
        assert.equal((await updates(client, current.id, "final", false)).length, 0);
        return { ...verified, decision: "blocked" };
      }
      const overlap = await parallelism(client, current, samples, mode);
      if (mode === "local-only") assert.equal(current.completion.outcome_count, 7);
      else await verifyPublication(client, state, current);
      return { ...verified, outcomes: current.completion.outcome_count, work_item_parallelism: overlap };
    },
  );
  assert.equal(result.local_requests, state.events.length);
  return result;
}

const modes = ["local-only", "full", "wrong-passage"];
async function main() {
  const { values } = parseArgs({
    options: {
      report: { type: "string" },
      inputs: { type: "string" },
      mode: { type: "string" },
      reference: { type: "boolean" },
      help: { type: "boolean" },
    },
  });
  if (values.help) {
    console.log(
      "node tests/compatibility/archives/council.mjs (--reference | --report REPORT --inputs ROOT)" +
        " [--mode local-only|full|wrong-passage]",
    );
    console.log("Signed source paths are rebound only to disposable registered copies. No live model or user profile.");
    return;
  }
  if (values.mode) assert.ok(modes.includes(values.mode), "Unknown council mode");
  let approved;
  if (values.reference) assert.ok(!values.report && !values.inputs, "Select one replay source.");
  else {
    const report = values.report ?? process.env.ZEEK_RELEASE_COUNCIL_REPORT;
    const root = values.inputs ?? process.env.ZEEK_RELEASE_COUNCIL_ROOT;
    assert.ok(report && root, "Provide both the approved report and input root or use --reference.");
    approved = evidenceSet(resolve(report), resolve(root));
  }
  for (const mode of values.mode ? [values.mode] : modes) console.log(JSON.stringify(await replay(approved, mode)));
}
if (import.meta.main) await main();
