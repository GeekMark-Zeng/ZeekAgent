import assert from "node:assert/strict";
import test from "node:test";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { checkClientImports } from "../../tooling/development/check-client-imports.mjs";

function check(t, group, text, filename = "example.ts") {
  const root = mkdtempSync(join(tmpdir(), "studio-boundaries-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of ["client-sdk", "client-core", "desktop-bridge", "design-system", "../contracts/ipc"])
    mkdirSync(join(root, "packages", name), { recursive: true });
  writeFileSync(join(root, "packages", group, filename), text);
  return checkClientImports(join(root, "packages"));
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

test("IPC types must not pull the trusted host into the renderer", t => {
  assert.equal(check(t, "../contracts/ipc", 'import type { T } from "../../apps/desktop/main"').length, 1);
});

test("shared controls cannot reach application state through JSX", t => {
  const source = 'import { api } from "../../apps/studio/state"; export const X = () => <p>{api}</p>';
  assert.equal(check(t, "design-system", source, "view.tsx").length, 1);
});
