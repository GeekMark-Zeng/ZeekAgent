import assert from "node:assert/strict";
import test from "node:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { checkClientImports } from "../scripts/check-client-imports.mjs";

function check(t, group, text) {
  const root = mkdtempSync(join(tmpdir(), "studio-boundaries-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of ["client-sdk", "client-core"]) mkdirSync(join(root, name));
  writeFileSync(join(root, group, "example.ts"), text);
  return checkClientImports(root);
}

test("a type-only transport dependency is allowed in the core", t => {
  assert.deepEqual(check(t, "client-core", 'import type { Request } from "../client-sdk/transport"'), []);
});

test("an SDK re-export cannot depend on the state cache", t => {
  assert.equal(check(t, "client-sdk", 'export * from "../client-core/api"').length, 1);
});

test("a nested desktop import cannot evade the client boundary", t => {
  assert.equal(check(t, "client-core", 'async function load() { return import("electron") }').length, 1);
});
