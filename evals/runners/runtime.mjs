// The release under test cannot supply its own expected source fingerprint.
// Use the same inputs as the packager and check the actual bytes on disk.
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";

import { layout } from "../../tooling/layout.mjs";
import { checked, target, verifyRuntime } from "../../tooling/packaging/native-runtime.mjs";
import { sidecarFingerprint } from "../../tooling/packaging/sidecar-fingerprint.mjs";

const { repository } = layout();
export const runtime = join(repository, "desktop-resources/core-runtime");

function inventory(directory, sourceHash, command) {
  if (!verifyRuntime(directory, sourceHash)) {
    throw new Error("The runtime is incomplete or built from different sources. Run npm run " + command + ".");
  }
  return createHash("sha256").update(readFileSync(join(directory, "studio-runtime.json"))).digest("hex");
}

export function checkedRuntime({ build, release } = {}) {
  const compiler = checked(repository, "rustc", ["-vV"]);
  if (!compiler.split(/\r?\n/).includes("host: " + target)) {
    throw new Error("The benchmark requires the same Windows x64 MSVC toolchain as the packaged service.");
  }
  const sourceHash = sidecarFingerprint(repository, compiler, target);
  if (build && resolve(build) !== repository && sidecarFingerprint(build, compiler, target) !== sourceHash) {
    throw new Error("The benchmark fixture build differs from the current native sources.");
  }
  const receiptHash = inventory(runtime, sourceHash, "prepare:sidecar");
  if (release && inventory(join(release, "core-runtime"), sourceHash, "desktop:pack") !== receiptHash) {
    throw new Error("Studio and the measured service have different manifests. Run npm run desktop:pack.");
  }
  return { sourceHash, receiptHash };
}

if (import.meta.main) {
  const { values } = parseArgs({ options: { release: { type: "string" }, build: { type: "string" } } });
  console.log(JSON.stringify(checkedRuntime(values)));
}
