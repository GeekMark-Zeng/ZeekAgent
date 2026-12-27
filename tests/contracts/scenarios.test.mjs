import test from "node:test";
import { spawnSync } from "node:child_process";
import assert from "node:assert/strict";
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const render = (name) => spawnSync(process.execPath, [resolve(import.meta.dirname, "../../evals/runners/room.mjs"), name],
  { encoding: "utf8" });

test("the room evaluation substitutes only its project name", () => {
  const first = render("sundial-a");
  assert.equal(first.status, 0);
  assert.match(first.stdout, /sundial-a/);
  assert.equal(first.stdout.replace("sundial-a", "sundial-b"), render("sundial-b").stdout);
});

test("the evaluation refuses to inject a path or another instruction", () => {
  assert.notEqual(render("sundial-../other").status, 0);
  assert.notEqual(render("sundial-a\nchange scope").status, 0);
});

test("the direct comparison prints the identical unmodified request for every mode", () => {
  const scenario = JSON.parse(readFileSync(resolve(import.meta.dirname, "../../evals/scenarios/booking.json")));
  const outcome = render("--direct");
  assert.equal(outcome.status, 0);
  assert.equal(outcome.stdout.trimEnd(), scenario.prompt);
});

test("the Windows load gate reports a missing isolated browser runtime before dispatch", {
  skip: process.platform !== "win32",
}, (t) => {
  const root = mkdtempSync(join(tmpdir(), "zeek-load-preflight-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(join(root, "evals/runners"), { recursive: true });
  mkdirSync(join(root, "tooling/packaging"), { recursive: true });
  for (const file of [
    "evals/runners/load.mjs",
    "evals/runners/runtime.mjs",
    "tooling/layout.mjs",
    "tooling/packaging/native-runtime.mjs",
    "tooling/packaging/sidecar-fingerprint.mjs",
  ]) {
    copyFileSync(resolve(import.meta.dirname, "../..", file), join(root, file));
  }
  writeFileSync(join(root, "tooling/core.mjs"), 'throw new Error("unexpected dispatch");');
  const result = spawnSync(process.execPath, [join(root, "evals/runners/load.mjs")], { encoding: "utf8" });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /npm run prepare:sidecar/);
  assert.doesNotMatch(result.stderr, /unexpected dispatch/);
});
