import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";

function* sources(directory, assets) {
  if (!existsSync(directory)) return;
  const entries = readdirSync(directory, { withFileTypes: true });
  for (const entry of entries.sort((a, b) =>
    a.name.localeCompare(b.name, "en"),
  )) {
    if (
      [
        "target",
        "node_modules",
        "tests",
        "__pycache__",
        ".pytest_cache",
      ].includes(entry.name)
    )
      continue;
    const path = join(directory, entry.name);
    if (entry.isDirectory()) yield* sources(path, assets);
    else if (assets || /\.(?:rs|sql|toml|mjs)$/.test(entry.name)) {
      if (entry.isSymbolicLink())
        throw new Error("A native build input is a symbolic link.");
      if (/^node(?:\.exe|-.*LICENSE\.txt)$/i.test(entry.name)) continue;
      yield path;
    }
  }
}

export function sidecarFingerprint(
  repository,
  compiler,
  target,
  nodeVersion = process.version,
) {
  const hash = createHash("sha256").update(
    JSON.stringify(["native-1", compiler, target, nodeVersion]),
  );
  const inputs = [
    "Cargo.toml",
    "Cargo.lock",
    "tooling/packaging/prepare-sidecar.mjs",
    "tooling/packaging/sidecar-fingerprint.mjs",
    "tooling/packaging/prepare-browser-sdk.mjs",
    "tooling/packaging/prepare-node-license.mjs",
    "tooling/packaging/native-runtime.mjs",
    "tooling/build/generated-directory.mjs",
  ].map((name) => join(repository, name));
  for (const folder of [
    "apps/cli",
    "apps/server",
    "apps/supervisor",
    "tooling/migration/native",
    "adapters",
    "core",
    "harnesses",
    ".cargo",
  ]) {
    inputs.push(...sources(join(repository, folder), false));
  }
  for (const folder of [
    "contracts/api/openapi",
    "contracts/events",
    "contracts/schemas",
    "resources/vendor/mxc",
    "resources/browser_sdk",
    "resources/project-runners",
    "resources/agents",
    "resources/prompts",
    "resources/providers",
    "resources/skills",
    "resources/workflows",
  ]) {
    inputs.push(...sources(join(repository, folder), true));
  }
  for (const path of inputs) {
    const file = relative(repository, path).split(sep).join("/");
    const contents = readFileSync(path);
    hash.update(JSON.stringify([file, contents.byteLength])).update(contents);
  }
  return hash.digest("hex");
}
