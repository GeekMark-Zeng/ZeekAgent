import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { sidecarFingerprint } from "../scripts/sidecar-fingerprint.mjs";

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "studio-fingerprint-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const name of [
    "CoreService/uv.lock", "CoreService/pyproject.toml", "CoreService/build_backend.py",
    "CoreService/src/builtin/browser_sdk/launch.cjs", "StudioClient/sidecar/studio_core.py",
    "StudioClient/scripts/prepare-sidecar.mjs", "StudioClient/scripts/sidecar-fingerprint.mjs",
    "StudioClient/scripts/prepare-browser-sdk.mjs", "StudioClient/scripts/prepare-node-license.mjs",
    "StudioClient/scripts/prepare-provider-sdks.py", "StudioClient/scripts/generated-directory.mjs",
  ]) {
    const file = join(root, name);
    mkdirSync(dirname(file), { recursive: true });
    writeFileSync(file, name);
  }
  return {
    browserSdk: join(root, "CoreService/src/builtin/browser_sdk"),
    digest: (nodeVersion = process.version) =>
      sidecarFingerprint(join(root, "StudioClient"), "3.12", "win", nodeVersion),
  };
}

test("CoreService developer browser binaries do not invalidate the packaged sidecar", (t) => {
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
