import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { join, resolve } from "node:path";
import { buildHelper } from "../../evals/runners/build.mjs";
import { cases, materialize } from "../../evals/suites/cases.mjs";

const options = { skip: process.platform !== "win32" || process.env.ZEEK_EVAL_SANDBOX !== "1" };
const repo = resolve(import.meta.dirname, "../..");
let executable;

async function sample(t) {
  executable ??= buildHelper("zeekagent-grade");
  const root = join(repo, ".dev/studio-client/tmp");
  await mkdir(root, { recursive: true });
  const scratch = await mkdtemp(join(await realpath(root), "isolated grade "));
  t.after(async () => {
    assert.equal(await realpath(scratch), scratch);
    await rm(scratch, { recursive: true, maxRetries: 4 });
  });
  return scratch;
}

function run(...args) {
  return spawnSync(executable, args, { encoding: "utf8", windowsHide: true, timeout: 25_000 });
}

test("a staged checker can run a child and persist a database only in ephemeral storage", options, async (t) => {
  const dir = await sample(t);
  const project = join(dir, "project with spaces");
  await mkdir(project);
  await writeFile(join(dir, "outside.txt"), "private");
  await writeFile(
    join(project, "invoke child.mjs"),
    [
      "import {execFileSync} from 'node:child_process';",
      "import {mkdtempSync, readFileSync, writeFileSync} from 'node:fs';",
      "import {tmpdir} from 'node:os';",
      "import assert from 'node:assert/strict';",
      "import {join} from 'node:path';",
      "const path = mkdtempSync(join(tmpdir(),'child '));",
      "assert.throws(() => writeFileSync('unexpected.txt','bad'));",
      "assert.throws(() => readFileSync('../outside.txt'));",
      "const reply = execFileSync(process.execPath,['worker.mjs',join(path,'db.sqlite')],{encoding:'utf8'});",
      "assert.equal(reply.trim(),'16');",
      "console.log(path);",
    ].join("\n"),
  );
  await writeFile(
    join(project, "worker.mjs"),
    [
      "import {DatabaseSync} from 'node:sqlite';",
      "const db=new DatabaseSync(process.argv[2]);",
      "db.exec('CREATE TABLE rows(x); INSERT INTO rows VALUES(16);');",
      "console.log(db.prepare('SELECT x FROM rows').get().x);",
      "db.close();",
    ].join("\n"),
  );
  const result = run("--check", project, "invoke child.mjs");
  assert.equal(result.status, 0, result.stderr + result.stdout);
  const receipt = JSON.parse(result.stdout);
  assert.ok(receipt.passed && receipt.exit_code === 0 && receipt.termination === "completed", receipt.stderr);
  assert.ok(receipt.stdout.trim());
  assert.ok(!existsSync(receipt.stdout.trim()));
  assert.ok(!existsSync(join(project, "unexpected.txt")));
});

test("a staged checker refuses the checkout and traversals before opening a sandbox", options, async (t) => {
  const dir = await sample(t);
  for (const args of [
    [repo, "test.mjs"],
    [dir, "..\\outside.mjs"],
    [dir, "-e.mjs"],
  ]) {
    assert.notEqual(run("--check", ...args).status, 0);
  }
});

test("the isolated oracle distinguishes broken and repaired code", options, async (t) => {
  const project = join(await sample(t), "fixture");
  await materialize(cases.get("stable-unique"), project);
  const outcome = () => {
    const result = run(project, "stable-unique");
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout);
  };
  assert.equal(outcome().passed, false);
  await writeFile(join(project, "unique.mjs"), "export const stableUnique = (values) => [...new Set(values)];");
  assert.equal(outcome().passed, true);
});
