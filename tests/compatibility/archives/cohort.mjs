// Compare completed root invocations. Queueing, child tasks and reviewers do
// not contribute to overlap. Publish no paths, identifiers or absolute dates.
import assert from "node:assert/strict";
import {
  finished,
  hyper,
  install,
  modelName,
  objective,
  planned,
  register,
  row,
  schema,
  tasks,
  wait,
} from "../coordination/scenario.mjs";

export function controlledDates(invocation) {
  const pair = [invocation.created_at, invocation.updated_at].map((time) => {
    const match = /(?:\.(\d{1,9}))?(?:Z|[+-]\d\d:\d\d)$/.exec(time);
    assert.ok(match, "Explicit timestamp offset required");
    const value = Date.parse(time) * 1000 + Number((match[1] ?? "").padEnd(6, "0").slice(3, 6));
    assert.ok(Number.isSafeInteger(value));
    return value;
  });
  assert.ok(pair[0] < pair[1], "Missing main-agent execution interval");
  return pair;
}

export function intersection(intervals) {
  assert.ok(intervals.length);
  const origin = Math.min(...intervals.map(([lo]) => lo));
  const spans = intervals.map(([a, b]) => [a - origin, b - origin]).sort(([a, b], [c, d]) => a - c || b - d);
  const boundaries = [...new Set(spans.flat())].sort((a, b) => a - b);
  let peak_items = [],
    peak_interval_us;
  for (let n = 1; n < boundaries.length; n++) {
    const left = boundaries[n - 1];
    const active = spans.flatMap(([a, b], i) => (a <= left && left < b ? [i + 1] : []));
    if (active.length > peak_items.length) {
      peak_items = active;
      peak_interval_us = [left, boundaries[n]];
    }
  }
  return { intervals_us: spans, peak: peak_items.length, peak_items, peak_interval_us };
}

export async function parallelism(client, goal, samples, scenario) {
  const { work_item_count: count, input_revision: revision } = goal;
  assert.equal(samples.length, count);
  assert.equal(goal.closure, "completed");
  assert.equal(goal.completion.input_revision, revision);
  for (const key of ["source_input_id", "id", "workspace_id", "session_id", "development_id", "run_id"]) {
    const values = samples.map(({ task }) => task[key]);
    assert.ok(values.every(Boolean));
    assert.equal(new Set(values).size, key === "source_input_id" ? 1 : count, key);
  }
  const spans = samples.map(({ task, run, invocations }) => {
    assert.equal(task.objective_id, goal.id);
    assert.equal(task.input_revision, revision);
    assert.equal(task.run_id, run.id);
    assert.equal(task.session_id, run.session_id);
    assert.equal(task.development_id, run.development_id);
    assert.equal(run.execution_limit.work_item_id, task.id);
    assert.equal(task.execution.generation, 1);
    assert.equal(run.generation, 1);
    assert.ok(!run.retry_of_run_id);
    assert.equal(run.status, "succeeded");
    assert.ok(!invocations.next_cursor);
    const main = row({ items: invocations.items.filter((v) => v.kind === "main_agent") });
    assert.equal(main.run_id, run.id);
    assert.equal(main.generation, run.generation);
    assert.equal(main.status, "succeeded");
    assert.equal(main.parent_id, null);
    return controlledDates(main);
  });
  const { capacity: limits } = await client.get(hyper);
  const capacity = Math.min(limits.managed_limit, limits.service_limit);
  const evidence = { scenario, count, capacity, ...intersection(spans) };
  assert.ok(evidence.peak >= 2 && evidence.peak <= capacity, JSON.stringify(evidence));
  return evidence;
}

export async function dispatch(client, endpoint, folders, text, { readonly = false, automatic = true } = {}) {
  const epoch = await install(client, endpoint, automatic);
  const ids = {};
  for (const [tag, folder] of Object.entries(folders)) ids[tag] = (await register(client, folder)).id;
  const count = Object.keys(ids).length;
  const path = await objective(client, epoch, text, {
    execution_settings: {
      permission_level: readonly ? "workspace_readonly" : "workspace_full",
      model_ref: modelName,
      harness_mode: "standard",
      verification_strategy: readonly ? "goal" : "standard",
    },
  });
  const plan = await planned(client, path);
  assert.equal(plan.planning.status, "proposed", plan.planning.reason);
  assert.equal(plan.work_item_count, count);
  assert.equal(plan.unassigned_required, 0);
  const page = await wait(client, tasks + "?objective_id=" + plan.id, (p) => p.items.length === count);
  const urls = {};
  for (const [tag, id] of Object.entries(ids)) {
    const task = row({ items: page.items.filter((item) => item.workspace_id === id) });
    urls[tag] = tasks + "/" + task.id;
  }
  return { path, ids, urls, plan };
}
export async function readRun(client, url, permission, runTimeout = 8_000) {
  const started = await wait(client, url, (task) => task.run_id);
  const run = await finished(client, started.run_id, runTimeout);
  assert.equal(run.status, "succeeded", run.reason);
  const task = schema("HyperTaskDetail", await client.get(url));
  assert.equal(task.run_permission, permission);
  assert.equal(run.generation, 1);
  assert.ok(!run.retry_of_run_id);
  const report = run.phases.find((p) => p.details.reports)?.details.reports.acceptance.report;
  assert.equal(report?.status, "passed");
  const invocations = await client.get("/runs/" + run.id + "/invocations");
  return { task, run, invocations, report };
}
