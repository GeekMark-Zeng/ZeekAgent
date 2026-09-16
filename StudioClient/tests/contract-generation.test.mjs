import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdtemp, mkdir, copyFile, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve, sep } from "node:path";
import { spawnSync } from "node:child_process";

async function fixture(t) {
  const root = await mkdtemp(join(tmpdir(), "studio-contract-generation-"));
  t.after(async () => {
    assert.ok(resolve(root).startsWith(resolve(tmpdir()) + sep));
    await rm(root, { recursive: true, force: true });
  });
  const studio = join(root, "StudioClient");
  const docs = join(root, "CoreService/docs");
  const script = join(studio, "scripts/generate-contracts.mjs");
  await mkdir(join(studio, "scripts"), { recursive: true });
  await mkdir(join(docs, "api/openapi"), { recursive: true });
  await copyFile(new URL("../scripts/generate-contracts.mjs", import.meta.url), script);
  await writeFile(join(docs, "api/openapi/openapi.json"), JSON.stringify({ info: { version: "test" }, paths: {}, components: { schemas: {} } }));
  await writeFile(join(docs, "README.md"), "# Documents\n\n[Guide](guide.md)\n");
  const original = "# Guide\n\n## Running\n\nRun the application.\n";
  const guide = join(docs, "guide.md");
  await writeFile(guide, original);
  const run = (...args) => spawnSync(process.execPath, [script, ...args], { cwd: studio, encoding: "utf8", windowsHide: true });
  const generated = run();
  assert.equal(generated.status, 0, generated.stderr);
  return { run, guide, original };
}

test("contract generation stays in sync after a CRLF checkout of source documents", async t => {
  const { run, guide, original } = await fixture(t);
  await writeFile(guide, original.replaceAll("\n", "\r\n"));
  const checked = run("--check");
  assert.equal(checked.status, 0, checked.stderr);
});

test("contract generation still detects source document content changes", async t => {
  const { run, guide, original } = await fixture(t);
  await writeFile(guide, original.replace("Run the application.", "Run the updated application."));
  const checked = run("--check");
  assert.notEqual(checked.status, 0);
  assert.match(checked.stderr, /Generated contract drift: docs\/source-documents\.md/);
});
