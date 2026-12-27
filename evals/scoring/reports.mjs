import assert from "node:assert/strict";
import { isDeepStrictEqual } from "node:util";
import { cases } from "../suites/cases.mjs";

export const suite = "zeek-coding-node-v1";

export function validatePlan(names, repeats) {
  assert.ok(Number.isInteger(repeats) && repeats >= 1 && repeats <= 20, "Expected 1..20 repeats");
  assert.ok(Array.isArray(names) && names.length && names.every((name) => cases.has(name)));
  assert.equal(names.length, new Set(names).size, "Duplicate cases");
}

function index(report) {
  assert.equal(report.suite, suite);
  validatePlan(report.cases, report.repeats);
  assert.ok(!report.incomplete);
  const trials = new Map();
  for (const record of report.results) {
    const key = record.case + "/" + record.repeat;
    assert.ok(!trials.has(key), "Duplicate trial");
    assert.ok(
      typeof record.passed === "boolean" && (!record.passed || record.status === "succeeded"),
      "Invalid grade",
    );
    assert.ok(report.cases.includes(record.case));
    assert.ok(Number.isInteger(record.repeat) && record.repeat >= 1 && record.repeat <= report.repeats);
    assert.ok(Number.isFinite(record.elapsed_seconds) && record.elapsed_seconds >= 0);
    trials.set(key, record);
  }
  assert.equal(trials.size, report.repeats * report.cases.length, "Incomplete trial matrix");
  return trials;
}

export function compare(baseline, enhanced) {
  const left = index(baseline),
    right = index(enhanced);
  assert.deepEqual(new Set(left.keys()), new Set(right.keys()));
  for (const field of ["model_ref", "conditions", "evaluation_mode"]) {
    assert.ok(baseline[field]);
    assert.equal(baseline[field], enhanced[field], "Inconsistent trial conditions: " + field);
  }
  const warnings = ["The caller declares equivalent model and configuration settings."];
  const rows = [...left.keys()].sort().map((key) => {
    const before = left.get(key),
      after = right.get(key);
    if (!before.observed_models?.length || !isDeepStrictEqual(before.observed_models, after.observed_models)) {
      warnings.push(key + ": different or missing model records");
    }
    for (const field of ["model_ref", "reasoning_effort", "context_window_tokens", "max_output_tokens"]) {
      if (before.context?.[field] !== after.context?.[field]) warnings.push(key + ": different observed " + field);
    }
    const row = {
      case: before.case,
      repeat: before.repeat,
      baseline_passed: before.passed,
      enhanced_passed: after.passed,
      baseline_status: before.status,
      enhanced_status: after.status,
      elapsed_seconds_delta: after.elapsed_seconds - before.elapsed_seconds,
    };
    for (const field of ["total_tokens", "input_tokens", "output_tokens"]) {
      const a = before.usage?.[field],
        b = after.usage?.[field];
      row[field + "_delta"] = Number.isSafeInteger(a) && Number.isSafeInteger(b) ? b - a : null;
    }
    return row;
  });
  return {
    suite,
    trials: rows.length,
    baseline_passed: rows.filter((r) => r.baseline_passed).length,
    enhanced_passed: rows.filter((r) => r.enhanced_passed).length,
    warnings,
    rows,
  };
}
