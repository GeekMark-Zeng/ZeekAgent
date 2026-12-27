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

test("the architecture gate checks native dependencies, the published service surface and regressions", () => {
  const { scripts } = manifest("package.json");
  for (const key of ["check:architecture", "check:contracts", "test:entry"]) {
    assert.ok(scripts[key], key);
    assert.ok(scripts["ci:architecture"]?.split(" && ").includes("npm run " + key), key);
  }
  assert.match(scripts["test:entry"], /tests\/rust-architecture\.test\.mjs/);
  assert.match(scripts["check:contracts"], /tooling\/development\/service-inventory\.mjs/);
  assert.equal(Object.keys(scripts).some(key => key.startsWith("fixtures:")), false);
});

test("standalone development resolves an explicit profile exactly once from the repository root", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  const argv = nativeCommand("serve", ["--port", "8767", "--data-dir", "my data"], root, { ZEEK_DATA_DIR: "unused" });
  assert.deepEqual(argv.slice(argv.indexOf("--") + 1), [
    "--port", "8767", "--data-dir", resolve(root, "my data"),
  ]);
});

test("a configured server profile takes priority over the development fallback", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  const argv = nativeCommand("serve", [], root, { ZEEK_DATA_DIR: "isolated data" });
  assert.deepEqual(argv.slice(argv.indexOf("--") + 1), ["--data-dir", resolve(root, "isolated data")]);
});

test("a blank configured profile cannot silently open another database", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  assert.throws(() => nativeCommand("serve", [], root, { ZEEK_DATA_DIR: " " }), /non-empty/);
});

test("a server flag cannot be mistaken for the offline maintenance entry", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  const argv = nativeCommand("cli", ["--data-dir=database"], root);
  assert.ok(argv.includes("zeekagent-server"));
  assert.ok(argv.includes(resolve(root, "database")));
});

test("offline maintenance has its own native binary and never receives a default data path", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  const argv = nativeCommand("cli", ["database", "verify-profile", "--target", "candidate"], root);
  assert.ok(argv.includes("zeekagent-migrate"));
  assert.deepEqual(argv.slice(argv.indexOf("--") + 1), ["verify-profile", "--target", "candidate"]);
});

test("a focused Rust test request stays limited to the requested package", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  assert.deepEqual(nativeCommand("test", ["-p", "zeekagent-runtime"], root),
    ["test", "--locked", "-p", "zeekagent-runtime"]);
});

test("a review can never implicitly select the standalone development profile", async () => {
  const { nativeCommand } = await import("../tooling/development/core-command.mjs");
  assert.throws(() => nativeCommand("serve", ["--review-sha256", "a".repeat(64)], root,
    { ZEEK_DATA_DIR: "working" }), /explicit/);
});
