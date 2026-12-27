import { test } from "node:test";
import { createHash } from "node:crypto";
import { verifyWebKit } from "../../tooling/packaging/prepare-browser-sdk.mjs";
import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { copyFileSync, cpSync, mkdirSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { sidecarFingerprint } from "../../tooling/packaging/sidecar-fingerprint.mjs";
import { nativePrograms, target, verifyRuntime, writeReceipt } from "../../tooling/packaging/native-runtime.mjs";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "studio-fingerprint-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of [
    "Cargo.lock",
    "Cargo.toml",
    "contracts/api/fetch-blocked-ports.json",
    "apps/supervisor/src/main.rs",
    "apps/server/src/main.rs",
    "tooling/migration/native/src/main.rs",
    "tooling/migration/native/src/export/layouts.json",
    "contracts/api/openapi/openapi.json",
    "contracts/events/stored-event.schema.json",
    "contracts/schemas/verification-report.schema.json",
    "adapters/storage/native/src/layout.sql",
    "resources/project-runners/retired.txt",
    "apps/cli/src/main.rs",
    "core/runtime/src/lib.rs",
    "adapters/sandbox/native/src/windows/bundled-node.mjs",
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

test("WebKit preparation checks pinned file paths and bytes, not an installation marker", (t) => {
  const kit = mkdtempSync(join(tmpdir(), "webkit-lock-"));
  t.after(() => rmSync(kit, { recursive: true, force: true }));
  const payload = "first";
  const file = "part.bin";
  const hash = createHash("sha256").update(payload).digest();
  const sha256 = createHash("sha256").update(file + "\0").update(hash).digest("hex");
  const lock = { files: [file], sha256 };
  writeFileSync(join(kit, file), payload);
  verifyWebKit(kit, lock);
  writeFileSync(join(kit, "other.bin"), payload);
  assert.throws(() => verifyWebKit(kit, { ...lock, files: ["other.bin"] }), /pinned build/);
  writeFileSync(join(kit, file), "stale");
  assert.throws(() => verifyWebKit(kit, lock), /pinned build/);
});

test("native build input changes invalidate the release cache", (t) => {
  const { root, digest } = fixture(t);
  for (const input of [
    "Cargo.lock",
    "contracts/api/fetch-blocked-ports.json",
    "apps/supervisor/src/main.rs",
    "adapters/storage/native/src/layout.sql",
    "tooling/migration/native/src/export/layouts.json",
    "adapters/sandbox/native/src/windows/bundled-node.mjs",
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

test("retired project runners are not release inputs", (t) => {
  const { root, digest } = fixture(t);
  const before = digest();
  writeFileSync(join(root, "resources/project-runners/retired.txt"), "ignored");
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

// Exercise the real launcher against an isolated checkout. The only reachable
// fixture driver prints its arguments and never starts Electron or a workload.
function benchmark(t) {
  const { root } = fixture(t);
  const source = join(import.meta.dirname, "../..");
  const runners = "evals/runners";
  mkdirSync(join(root, runners), { recursive: true });
  for (const name of [
    "tooling/layout.mjs", "tooling/packaging/native-runtime.mjs", "tooling/packaging/sidecar-fingerprint.mjs",
    ...readdirSync(join(source, runners)).filter((name) => name.endsWith(".mjs")).map((name) => join(runners, name)),
  ]) copyFileSync(join(source, name), join(root, name));
  const electron = join(root, "node_modules/electron/dist/electron.exe");
  mkdirSync(dirname(electron), { recursive: true });
  writeFileSync(electron, "fixture");
  mkdirSync(join(root, "tests/benchmarks"), { recursive: true });
  writeFileSync(join(root, "tests/benchmarks/driver.mjs"), `
    console.log(JSON.stringify({ mode: process.argv[2], worker: process.env.ZEEK_TEST_NATIVE_BROWSER }));
  `);
  const runtime = join(root, "desktop-resources/core-runtime");
  cpSync(distribution(t), runtime, { recursive: true });
  const compiler = execFileSync("rustc", ["-vV"], { encoding: "utf8", windowsHide: true }).trim();
  const fingerprint = sidecarFingerprint(root, compiler, target);
  writeReceipt(runtime, fingerprint, 243, compiler);
  assert.ok(verifyRuntime(runtime, fingerprint));
  function launch(...flags) {
    return spawnSync(process.execPath, [join(root, runners, "load.mjs"), ...flags], {
      cwd: root, encoding: "utf8", windowsHide: true, timeout: 15000,
    });
  }
  return { root, runtime, launch };
}

const windows = { skip: process.platform !== "win32" };
test("all release samples require a package built from the current sources", windows, (t) => {
  const { root, launch } = benchmark(t);
  writeFileSync(join(root, "apps/server/src/main.rs"), "a newer service");
  for (const flags of [[], ["--endurance"]]) {
    const result = launch(...flags);
    assert.notEqual(result.status, 0, "A valid receipt from stale sources admitted a workload.");
    assert.match(result.stderr, /prepare:sidecar/);
    assert.doesNotMatch(result.stdout, /tests\/benchmarks/);
  }
});

test("the saturation and replay drivers share the verified packaged worker", windows, (t) => {
  const { runtime, launch } = benchmark(t);
  for (const flags of [[], ["--endurance"], ["--smoke"], ["--screenshots"]]) {
    const result = launch(...flags);
    assert.equal(result.status, 0, result.stderr);
    assert.deepEqual(JSON.parse(result.stdout.trim().split("\n").at(-1)), {
      mode: flags[0]?.slice(2) ?? "saturation", worker: runtime,
    });
  }
});

test("Studio load checks the shipped browser SDK even when program and receipt bytes match", windows, (t) => {
  const { root, runtime } = benchmark(t);
  const release = join(root, "release");
  cpSync(runtime, join(release, "core-runtime"), { recursive: true });
  const check = () => spawnSync(process.execPath, [
    join(root, "evals/runners/runtime.mjs"), "--build", root, "--release", release,
  ], { cwd: root, encoding: "utf8", windowsHide: true, timeout: 15000 });
  const ready = check();
  assert.equal(ready.status, 0, ready.stderr);
  assert.match(JSON.parse(ready.stdout).receiptHash, /^[0-9a-f]{64}$/);
  writeFileSync(join(release, "core-runtime/browser_sdk/launch.cjs"), "other bytes");
  assert.match(check().stderr, /desktop:pack/);
});

test("an older seed executable cannot be built from a different checkout for a load test", windows, (t) => {
  const { root } = benchmark(t);
  const old = fixture(t);
  const result = spawnSync(process.execPath, [join(root, "evals/runners/runtime.mjs"), "--build", old.root], {
    cwd: root, encoding: "utf8", windowsHide: true, timeout: 15000,
  });
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /fixture build differs/);
});

test("a successful drive is discarded when its package changes mid-measurement", windows, (t) => {
  const { root, launch } = benchmark(t);
  writeFileSync(join(root, "tests/benchmarks/driver.mjs"), `
    import { writeFileSync } from "node:fs";
    writeFileSync("desktop-resources/core-runtime/zeekagent-server.exe", "other bytes");
  `);
  const result = launch();
  assert.notEqual(result.status, 0);
  assert.match(result.stderr, /prepare:sidecar/);
});
