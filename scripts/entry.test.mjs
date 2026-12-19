import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import test from "node:test";

const root = resolve(import.meta.dirname, "..");
const manifest = (path) => JSON.parse(readFileSync(resolve(root, path), "utf8"));
test("root scripts delegate to existing Studio commands without installing a second workspace", () => {
  const pkg = manifest("package.json");
  const client = manifest("StudioClient/package.json");
  assert.equal(pkg.workspaces, undefined);
  for (const key of ["desktop:dev", "desktop:run", "desktop:pack", "desktop:build", "test", "build", "check:docs"]) {
    assert.ok(client.scripts[key]);
    assert.equal(pkg.scripts[key], "npm --prefix StudioClient run " + key + " --");
  }
});

test("CoreService entry preserves invalid command failures from any directory", () => {
  const result = spawnSync(process.execPath, [resolve(root, "scripts/core.mjs"), "invalid"], {
    cwd: resolve(root, "StudioClient"), encoding: "utf8",
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Expected setup/);
});
