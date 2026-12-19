import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { sidecarFingerprint } from "../../tooling/packaging/sidecar-fingerprint.mjs";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "studio-fingerprint-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of [
    "uv.lock", "pyproject.toml", "build_backend.py", "setup.py", "tooling/python_layout.py",
    "apps/server/main.py", "apps/cli/main.py", "core/run.py", "adapters/provider.py", "harnesses/standard.py", "evals/runners/run.py",
    "resources/browser_sdk/launch.cjs", "apps/desktop/sidecar/studio_core.py",
    "tooling/packaging/prepare-sidecar.mjs", "tooling/packaging/sidecar-fingerprint.mjs",
    "tooling/packaging/prepare-browser-sdk.mjs", "tooling/packaging/prepare-node-license.mjs",
    "tooling/packaging/prepare-provider-sdks.py", "tooling/build/generated-directory.mjs",
  ]) {
    const file = join(root, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, name);
  }
  return {
    browserSdk: join(root, "resources/browser_sdk"),
    digest: (nodeVersion = process.version) =>
      sidecarFingerprint(root, "3.12", "win", nodeVersion),
  };
}

test("CoreService developer browser binaries do not invalidate the packaged apps/desktop/sidecar", (t) => {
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
