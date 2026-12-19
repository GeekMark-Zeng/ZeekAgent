import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, sep } from "node:path";

function walk(directory) {
  return readdirSync(directory, { withFileTypes: true })
    .sort((a, b) => a.name.localeCompare(b.name))
    .flatMap((entry) => {
      if (
        ["__pycache__", "target", "node_modules"].includes(entry.name) ||
        entry.name.endsWith(".egg-info")
      )
        return [];
      const path = join(directory, entry.name);
      return entry.isDirectory() ? walk(path) : [path];
    });
}

export function sidecarFingerprint(repository, pythonVersion, target, nodeVersion = process.version) {
  const browserSdk = join(repository, "resources/browser_sdk");
  const hash = createHash("sha256").update(JSON.stringify([pythonVersion, target, nodeVersion]));
  for (const file of [
    join(repository, "uv.lock"),
    join(repository, "pyproject.toml"),
    join(repository, "build_backend.py"),
    join(repository, "setup.py"),
    join(repository, "tooling/python_layout.py"),
    ...["apps/server", "apps/cli", "core", "adapters", "resources", "harnesses", "evals"]
      .flatMap(directory => walk(join(repository, directory))).filter(file =>
      dirname(file) !== browserSdk || (!file.endsWith(`${sep}node.exe`) && !file.endsWith("-LICENSE.txt")),
    ),
    ...walk(join(repository, "apps/desktop/sidecar")).filter(
      (file) => file.endsWith(".py") && !file.includes(`${sep}tests${sep}`),
    ),
    join(repository, "tooling/packaging/prepare-sidecar.mjs"),
    join(repository, "tooling/packaging/sidecar-fingerprint.mjs"),
    join(repository, "tooling/packaging/prepare-browser-sdk.mjs"),
    join(repository, "tooling/packaging/prepare-node-license.mjs"),
    join(repository, "tooling/packaging/prepare-provider-sdks.py"),
    join(repository, "tooling/build/generated-directory.mjs"),
  ]) {
    hash.update(relative(repository, file).split(sep).join("/")).update("\0").update(readFileSync(file));
  }
  return hash.digest("hex");
}
