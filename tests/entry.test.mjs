import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";
import test from "node:test";

const root = resolve(import.meta.dirname, "..");
const manifest = (path) => JSON.parse(readFileSync(resolve(root, path), "utf8"));
test("root scripts build the desktop and Studio from one workspace", () => {
  const pkg = manifest("package.json");
  for (const app of ["desktop", "studio"]) {
    assert.ok(pkg.workspaces.includes("apps/" + app));
    assert.equal(manifest("apps/" + app + "/package.json").name, "@zeekagent/" + app);
  }
  for (const key of ["desktop:dev", "desktop:run", "desktop:pack", "desktop:build", "test", "build", "check:docs"]) {
    assert.ok(pkg.scripts[key]);
    assert.doesNotMatch(pkg.scripts[key], /--prefix/);
  }
});

test("CoreService entry preserves invalid command failures from any directory", () => {
  const result = spawnSync(process.execPath, [resolve(root, "tooling/core.mjs"), "invalid"], {
    cwd: resolve(root, "apps/studio"), encoding: "utf8",
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /Expected setup/);
});
