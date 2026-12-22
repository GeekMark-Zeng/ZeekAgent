import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { sidecarFingerprint } from "../../tooling/packaging/sidecar-fingerprint.mjs";
import { nativePrograms, verifyRuntime, writeReceipt } from "../../tooling/packaging/native-runtime.mjs";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "studio-fingerprint-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of [
    "Cargo.lock",
    "Cargo.toml",
    "apps/supervisor/src/main.rs",
    "apps/server/src/main.rs",
    "tooling/migration/native/src/main.rs",
    "contracts/api/openapi/openapi.json",
    "contracts/events/stored-event.schema.json",
    "contracts/schemas/verification-report.schema.json",
    "adapters/storage/native/src/layout.sql",
    "apps/server/main.py",
    "apps/cli/src/main.rs",
    "core/runtime/src/lib.rs",
    "harnesses/standard/native/src/lib.rs",
    "resources/browser_sdk/launch.cjs",
    "resources/browser_sdk/node-runtime.json",
    "tooling/packaging/prepare-sidecar.mjs",
    "tooling/packaging/sidecar-fingerprint.mjs",
    "tooling/packaging/prepare-browser-sdk.mjs",
    "tooling/packaging/prepare-node-license.mjs",
    "tooling/packaging/native-runtime.mjs",
    "tooling/build/generated-directory.mjs",
  ]) {
    const file = join(root, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, name);
  }
  return {
    root,
    browserSdk: join(root, "resources/browser_sdk"),
    digest: (nodeVersion = process.version) =>
      sidecarFingerprint(root, "rustc", "win", nodeVersion),
  };
}

test("native build input changes invalidate the release cache", (t) => {
  const { root, digest } = fixture(t);
  for (const input of [
    "Cargo.lock",
    "apps/supervisor/src/main.rs",
    "adapters/storage/native/src/layout.sql",
    "resources/browser_sdk/node-runtime.json",
    "contracts/api/openapi/openapi.json",
    "contracts/events/stored-event.schema.json",
    "contracts/schemas/verification-report.schema.json",
  ]) {
    const before = digest();
    writeFileSync(join(root, input), "updated");
    assert.notEqual(digest(), before, input);
  }
});

test("legacy services are not release inputs", (t) => {
  const { root, digest } = fixture(t);
  const before = digest();
  writeFileSync(join(root, "apps/server/main.py"), "legacy");
  assert.equal(digest(), before);
});

test("developer browser binaries do not invalidate the packaged SDK", (t) => {
  const { browserSdk, digest } = fixture(t);
  const initial = digest();
  writeFileSync(join(browserSdk, "node.exe"), "local developer copy");
  writeFileSync(join(browserSdk, "NODE-LICENSE.txt"), "local developer notice");
  assert.equal(digest(), initial);
  writeFileSync(join(browserSdk, "launch.cjs"), "updated launcher");
  assert.notEqual(digest(), initial);
});

test("a different Node runtime bundled by the packager invalidates its sidecar cache", (t) => {
  const { digest } = fixture(t);
  assert.notEqual(digest("v24.0.0"), digest("v26.0.0"));
});

function distribution(t) {
  const dir = mkdtempSync(join(tmpdir(), "studio-release-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  mkdirSync(join(dir, "browser_sdk"));
  const files = [
    ...nativePrograms, "wxc-exec.exe", "RUST-NOTICES.txt", "MXC-LICENSE.md",
    "browser_sdk/node.exe", "browser_sdk/NODE-LICENSE.txt", "browser_sdk/electron.cjs",
    "browser_sdk/launch.cjs", "browser_sdk/schemas.json",
  ];
  for (const name of files) writeFileSync(join(dir, name), "fixed bytes");
  writeReceipt(dir, "fingerprint", 243, "rustc");
  return dir;
}

test("the release check detects a same-size change before cache reuse", (t) => {
  const dir = distribution(t);
  assert.ok(verifyRuntime(dir, "fingerprint"));
  writeFileSync(join(dir, "zeekagent-server.exe"), "other bytes");
  assert.equal(verifyRuntime(dir, "fingerprint"), false);
});

test("a missing worker cannot be made valid by refreshing its manifest", (t) => {
  const dir = distribution(t);
  rmSync(join(dir, "zeekagent-browser-worker.exe"));
  writeReceipt(dir, "fingerprint", 243, "rustc");
  assert.equal(verifyRuntime(dir, "fingerprint"), false);
});

test("the generated image cannot contain a legacy runtime under a nested directory", (t) => {
  const dir = distribution(t);
  writeFileSync(join(dir, "browser_sdk/Python312.dll"), "legacy");
  assert.throws(() => writeReceipt(dir, "fingerprint", 243, "rustc"), /Legacy service files/);
});

test("refreshing a package receipt cannot hide a missing Node license", (t) => {
  const dir = distribution(t);
  rmSync(join(dir, "browser_sdk/NODE-LICENSE.txt"));
  writeReceipt(dir, "fingerprint", 243, "rustc");
  assert.equal(verifyRuntime(dir, "fingerprint"), false);
});
