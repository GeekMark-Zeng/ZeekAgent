import test from "node:test";
import { spawnSync } from "node:child_process";
import assert from "node:assert/strict";
import { resolve } from "node:path";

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
