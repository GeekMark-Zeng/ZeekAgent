import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { checkRustWorkspace } from "../tooling/development/check-rust-architecture.mjs";

// Let Cargo parse each fixture. Neither a network nor compilation should be
// required, even for target-specific and disabled dependency declarations.
function workspace(t, crates, { inherited = "", exclude = [] } = {}) {
  const root = mkdtempSync(join(tmpdir(), "native workspace-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const members = Object.keys(crates).filter((name) => !exclude.includes(name));
  writeFileSync(join(root, "Cargo.toml"), `[workspace]
resolver = "3"
members = ${JSON.stringify(members)}
exclude = ${JSON.stringify(exclude)}
[workspace.dependencies]
${inherited}
`);
  for (const [location, declarations] of Object.entries(crates)) {
    const dir = join(root, location);
    mkdirSync(join(dir, "src"), { recursive: true });
    writeFileSync(join(dir, "src/lib.rs"), 'compile_error!("metadata checks must not compile");');
    writeFileSync(join(dir, "Cargo.toml"), `[package]
name = "${location.replaceAll("/", "-")}"
version = "0.1.0"
edition = "2024"
${declarations}
`);
  }
  return checkRustWorkspace(root);
}

test("composition roots, new policies, static syntax parsers and test-only edges remain supported", (t) => {
  const issues = workspace(t, {
    "core/events": '[dev-dependencies]\npyo3 = "*"\nadapters-trace = { path="../../adapters/trace" }',
    "core/verification": '[dependencies]\nrustpython-ast = "*"\nrustpython-parser = "*"',
    "core/scheduler": '[dependencies]\ntokio = "*"',
    "core/runtime": '[dependencies]\nharnesses-reader = { path="../../harnesses/reader" }',
    "harnesses/reader": '[dependencies]\ncore-events = { path="../../core/events" }',
    "adapters/trace": '[dependencies]\ncore-events = { path="../../core/events" }\nrusqlite = "*"',
    "apps/service": '[dependencies]\nadapters-trace = { path="../../adapters/trace" }',
    "tooling/migration": '[dependencies]\nadapters-trace = { path="../../adapters/trace" }',
  });
  assert.deepEqual(issues, []);
});

test("a target-specific optional alias cannot reverse the core to storage boundary", (t) => {
  const issues = workspace(t, {
    "core/events": "[target.'cfg(windows)'.dependencies]\nlocal = { workspace = true, optional = true }",
    "adapters/storage": "",
  }, { inherited: 'local = { package = "adapters-storage", path = "adapters/storage" }' });
  assert.equal(issues.length, 1);
  assert.match(issues[0], /core\/events -> adapters\/storage .*as local, optional, cfg\(windows\)/);
});

test("a harness cannot acquire a platform driver through a renamed build dependency", (t) => {
  const issues = workspace(t, {
    "harnesses/reader": '[build-dependencies]\nx = { package="windows-sys", version="*" }',
  });
  assert.match(issues.join(), /harnesses\/reader -> windows-sys \(as x, build\)/);
});

test("a domain cannot import an async runtime indirectly through another core crate", (t) => {
  const issues = workspace(t, {
    "core/domain": '[dependencies]\ncore-events = { path="../events" }',
    "core/events": '[dependencies]\nother = { package="tokio", version="*" }',
  });
  assert.match(issues.join(), /core\/domain -> core\/events -> tokio \(as other\)/);
});

test("an adapter cannot assemble the service that is supposed to depend on it", (t) => {
  const issues = workspace(t, {
    "adapters/tracing": '[dependencies]\napps-service = { path="../../apps/service" }',
    "apps/service": "",
  });
  assert.match(issues.join(), /adapters\/tracing -> apps\/service/);
});

test("production cannot link the offline migration tool", (t) => {
  const issues = workspace(t, {
    "apps/server": '[dependencies]\ntooling-migration = { path="../../tooling/migration" }',
    "tooling/migration": "",
  });
  assert.match(issues.join(), /apps\/server -> tooling\/migration/);
});

test("an interpreter in a production adapter cannot hide behind a Cargo alias", (t) => {
  const issues = workspace(t, {
    "adapters/models": '[dependencies]\nengine = { package="pyo3", version="*", optional=true }',
  });
  assert.match(issues.join(), /adapters\/models -> pyo3 \(as engine, optional\)/);
});

test("a local non-member cannot conceal an uninspected production edge", (t) => {
  const issues = workspace(t, {
    "core/events": '[dependencies]\ninternal-helper = { path="../../internal/helper" }',
    "internal/helper": '[dependencies]\nrusqlite = "*"',
  }, { exclude: ["internal/helper"] });
  assert.match(issues.join(), /outside workspace membership: core\/events -> internal-helper/);
});

test("a non-virtual root cannot substitute for the selected workspace", (t) => {
  const root = mkdtempSync(join(tmpdir(), "package-root-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(join(root, "src"));
  writeFileSync(join(root, "src/lib.rs"), "");
  writeFileSync(join(root, "Cargo.toml"), '[package]\nname = "owner"\nversion = "1.0.0"\n[workspace]\n');
  assert.throws(() => checkRustWorkspace(root), /virtual workspace/);
});

test("a library target cannot import another layer's source file as its crate root", (t) => {
  const issues = workspace(t, {
    "core/domain": '[lib]\npath = "../../adapters/database/src/lib.rs"',
    "adapters/database": "",
  });
  assert.match(issues.join(), /outside its crate: core\/domain -> adapters\/database\/src\/lib.rs/);
});
