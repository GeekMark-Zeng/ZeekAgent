import { layout } from "../../tooling/layout.mjs";
import { createHash } from "node:crypto";
import { readdirSync, readFileSync } from "node:fs";
import { dirname, join, relative, resolve, sep } from "node:path";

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

export function sidecarFingerprint(studio, pythonVersion, target, nodeVersion = process.version) {
  const core = layout(dirname(studio)).core;
  const browserSdk = join(core, "src/builtin/browser_sdk");
  const repository = dirname(studio);
  const hash = createHash("sha256").update(JSON.stringify([pythonVersion, target, nodeVersion]));
  for (const file of [
    join(core, "uv.lock"),
    join(core, "pyproject.toml"),
    join(core, "build_backend.py"),
    ...walk(join(core, "src")).filter(file =>
      dirname(file) !== browserSdk || (!file.endsWith(`${sep}node.exe`) && !file.endsWith("-LICENSE.txt")),
    ),
    ...walk(join(studio, "sidecar")).filter(
      (file) => file.endsWith(".py") && !file.includes(`${sep}tests${sep}`),
    ),
    join(studio, "scripts/prepare-sidecar.mjs"),
    join(studio, "scripts/sidecar-fingerprint.mjs"),
    join(studio, "scripts/prepare-browser-sdk.mjs"),
    join(studio, "scripts/prepare-node-license.mjs"),
    join(studio, "scripts/prepare-provider-sdks.py"),
    join(studio, "scripts/generated-directory.mjs"),
  ]) {
    hash.update(relative(repository, file).split(sep).join("/")).update("\0").update(readFileSync(file));
  }
  return hash.digest("hex");
}
