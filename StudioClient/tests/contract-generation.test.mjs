import { test } from "node:test";
import assert from "node:assert/strict";
import {
  mkdtemp,
  mkdir,
  copyFile,
  writeFile,
  readFile,
  access,
  rm,
} from "node:fs/promises";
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
  const docs = join(root, "Docs/reference/api");
  const script = join(studio, "scripts/generate-contracts.mjs");
  await mkdir(join(studio, "scripts"), { recursive: true });
  await mkdir(join(root, "tooling"));
  await copyFile(new URL("../../tooling/layout.mjs", import.meta.url), join(root, "tooling/layout.mjs"));
  await mkdir(docs, { recursive: true });
  await mkdir(join(root, "contracts/api/openapi"), { recursive: true });
  await writeFile(join(docs, "schema-notes.zh-CN.json"), JSON.stringify({ "State | outcome": "\u72b6\u6001\u4e0e\u7ed3\u679c" }));
  await copyFile(
    new URL("../scripts/generate-contracts.mjs", import.meta.url),
    script,
  );
  await writeFile(
    join(docs, "../../../contracts/api/openapi/openapi.json"),
    JSON.stringify({
      info: { version: "test" },
      paths: {},
      components: { schemas: {} },
    }),
  );
  const run = (...args) =>
    spawnSync(process.execPath, [script, ...args], {
      cwd: studio,
      encoding: "utf8",
      windowsHide: true,
    });
  const generated = run();
  assert.equal(generated.status, 0, generated.stderr);
  return { run, studio, docs };
}

test("contracts distinguish impossible values, empty objects and unconstrained JSON", async (t) => {
  const { run, studio, docs } = await fixture(t);
  const source = join(docs, "../../../contracts/api/openapi/openapi.json");
  const spec = JSON.parse(await readFile(source, "utf8"));
  spec.components.schemas = { Impossible: false, AnyValue: true, Empty: { type: "object", additionalProperties: false } };
  spec.paths["/v1/probe"] = { post: { operationId: "probe", requestBody: {
    required: true, content: { "application/json": { schema: false } },
  }, responses: { "200": { content: { "application/json": { schema: false } } } } } };
  await writeFile(source, JSON.stringify(spec));
  const generated = run();
  assert.equal(generated.status, 0, generated.stderr);
  const readModel = name => readFile(join(studio, "packages/client-sdk/generated/models", name + ".ts"), "utf8");
  assert.match(await readModel("Impossible"), /type Impossible = never;/);
  assert.match(await readModel("AnyValue"), /type AnyValue = unknown;/);
  assert.match(await readModel("Empty"), /type Empty = Record<string, never>;/);
  const operations = JSON.parse(await readFile(join(studio, "packages/client-sdk/generated/operations.json"), "utf8"));
  assert.deepEqual(operations[0].body, { not: {} });
  const types = await readFile(join(studio, "packages/client-sdk/generated/operation-types.ts"), "utf8");
  assert.match(types, /body: never; response: never/);
});

test("contract generation writes the operation catalog into centralized documentation", async (t) => {
  const { run, studio, docs } = await fixture(t);
  const catalog = await readFile(join(docs, "operations.md"), "utf8");
  assert.match(catalog, /0 operations/);
  await assert.rejects(access(join(studio, "docs")));
  const checked = run("--check");
  assert.equal(checked.status, 0, checked.stderr);
});

test("both reference languages link to their counterpart and contain the same contract", async (t) => {
  const { docs, run } = await fixture(t);
  for (const name of ["api-models", "operations"]) {
    const english = await readFile(join(docs, name + ".md"), "utf8");
    const chinese = await readFile(join(docs, name + ".zh-CN.md"), "utf8");
    assert.ok(english.includes("(" + name + ".zh-CN.md)"));
    assert.ok(chinese.includes("(" + name + ".md)"));
    assert.doesNotMatch(english + chinese, /archive\//);
    assert.match(chinese, /[\u4e00-\u9fff]/);
  }
  await writeFile(join(docs, "operations.zh-CN.md"), "Out of date");
  assert.notEqual(run("--check").status, 0);
});

test("contract generation still detects changes in the authoritative API contract", async (t) => {
  const { run, docs } = await fixture(t);
  const source = join(docs, "../../../contracts/api/openapi/openapi.json");
  const spec = JSON.parse(await readFile(source, "utf8"));
  spec.info.version = "updated";
  await writeFile(source, JSON.stringify(spec));
  const checked = run("--check");
  assert.notEqual(checked.status, 0);
  assert.match(
    checked.stderr,
    /Generated contract drift:.*packages\/client-sdk\/generated\/manifest\.json/,
  );
});

test("model documentation includes contract fields and detects generated reference drift", async (t) => {
  const { run, docs } = await fixture(t);
  const source = join(docs, "../../../contracts/api/openapi/openapi.json");
  const spec = JSON.parse(await readFile(source, "utf8"));
  spec.components.schemas.Task = {
    type: "object",
    required: ["status"],
    properties: {
      status: {
        type: "string",
        enum: ["active", "done"],
        description: "State | outcome",
      },
      generation: { type: "integer", minimum: 1, default: 1 },
    },
    additionalProperties: false,
  };
  await writeFile(source, JSON.stringify(spec));
  assert.equal(run().status, 0);
  const reference = join(docs, "api-models.md");
  const body = await readFile(reference, "utf8");
  assert.match(body, /1 models/);
  assert.match(body, /## Task/);
  assert.match(body, /\| status \| yes \|/);
  assert.match(body, /\| generation \| no \|/);
  assert.match(body, /State \\\| outcome/);
  assert.match(body, /minimum.*1/);
  const localized = await readFile(join(docs, "api-models.zh-CN.md"), "utf8");
  assert.match(localized, /\u72b6\u6001\u4e0e\u7ed3\u679c/);
  assert.match(localized, /minimum.*1/);
  await writeFile(reference, body.replace("State", "Changed"));
  const checked = run("--check");
  assert.notEqual(checked.status, 0);
  assert.match(
    checked.stderr,
    /Generated contract drift:.*Docs\/reference\/api\/api-models\.md/,
  );
});
