import assert from "node:assert/strict";
import test from "node:test";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { cases, materialize } from "../../evals/suites/cases.mjs";
import { compare, suite } from "../../evals/scoring/reports.mjs";
import { inventory, grade } from "../../evals/scoring/grading.mjs";
import { localOrigin } from "../../evals/runners/coding.mjs";

async function project(t, name = "stable-unique") {
  const root = await mkdtemp(join(tmpdir(), "zeek-eval-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const directory = join(root, "workspace");
  await materialize(cases.get(name), directory);
  return directory;
}

const sample = () => ({
  suite,
  cases: ["greeting"],
  repeats: 1,
  model_ref: "local/base",
  conditions: "same",
  evaluation_mode: "trusted_local",
  results: [
    {
      case: "greeting",
      repeat: 1,
      status: "succeeded",
      passed: true,
      elapsed_seconds: 2,
      usage: { input_tokens: 12, output_tokens: 3, total_tokens: 15 },
    },
  ],
});

test("evaluation plans never reuse a previous trial directory", async (t) => {
  const path = await project(t);
  await assert.rejects(materialize(cases.get("greeting"), path), /EEXIST/);
  assert.equal(await readFile(join(path, "unique.mjs"), "utf8"), cases.get("stable-unique").files["unique.mjs"]);
});

test("a changed user file stops grading before oracle execution", async (t) => {
  const path = await project(t);
  await writeFile(join(path, "USER_NOTES.md"), "changed");
  const result = await grade("stable-unique", path, () => assert.fail("unexpected execution"));
  assert.deepEqual(result.disallowed, ["USER_NOTES.md"]);
  assert.equal(result.passed, false);
});

test("a modified grading tree cannot pass with a successful process receipt", async (t) => {
  const path = await project(t);
  const result = await grade("stable-unique", path, async () => {
    await writeFile(join(path, "unique.mjs"), "changed");
    return { passed: true, termination: "completed", exit_code: 0 };
  });
  assert.equal(result.stable_during_grading, false);
  assert.equal(result.passed, false);
});

test("an oversized candidate file rejects the evaluation", async (t) => {
  const path = await project(t);
  await writeFile(join(path, "unique.mjs"), Buffer.alloc(1_048_577));
  await assert.rejects(inventory(path), /file size/);
});

test("paired comparison rejects repeated results", () => {
  const baseline = sample();
  baseline.results.push({ ...baseline.results[0] });
  assert.throws(() => compare(baseline, sample()), /Duplicate/);
});

test("paired comparison does not convert unavailable usage into savings", () => {
  const enhanced = sample();
  enhanced.results[0].usage = null;
  const result = compare(sample(), enhanced);
  assert.equal(result.rows[0].total_tokens_delta, null);
});

test("a failed execution cannot be marked passed", () => {
  const report = sample();
  report.results[0].status = "failed";
  assert.throws(() => compare(report, sample()), /grade/);
});

test("evaluation does not route cases to remote, credentialed or nested endpoints", () => {
  for (const url of [
    "https://example.com",
    "http://a:b@localhost",
    "http://127.0.0.1/path",
    "http://localhost#tag",
  ]) {
    assert.throws(() => localOrigin(url));
  }
  assert.equal(localOrigin("http://127.0.0.1:8765/"), "http://127.0.0.1:8765");
});
