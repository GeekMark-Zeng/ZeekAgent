import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { layout } from "../layout.mjs";
import {
  assertRuntimeStopped,
  recoverGeneratedDirectory,
  replaceGeneratedDirectory,
} from "../build/generated-directory.mjs";
import { prepareBrowserSdk } from "./prepare-browser-sdk.mjs";
import { sidecarFingerprint } from "./sidecar-fingerprint.mjs";
import {
  checked,
  checkStudioUpdate,
  prepareNative,
  target,
  verifyRuntime,
  writeReceipt,
} from "./native-runtime.mjs";

const { repository, artifacts, resources } = layout();
const build = join(artifacts, "studio-client/cache/core-runtime");
const destination = join(repository, "desktop-resources/core-runtime");
if (process.platform !== "win32" || process.arch !== "x64") {
  throw new Error("The bundled runtime requires Windows x64.");
}
const compiler = checked(repository, "rustc", ["-vV"]);
if (!compiler.split(/\r?\n/).includes("host: " + target)) {
  throw new Error(
    "The bundled runtime requires the Windows x64 MSVC toolchain.",
  );
}
const fingerprint = () => sidecarFingerprint(repository, compiler, target);
mkdirSync(dirname(destination), { recursive: true });
recoverGeneratedDirectory(destination, dirname(destination));
const sourceHash = fingerprint();
if (
  !process.argv.includes("--force") &&
  verifyRuntime(destination, sourceHash)
) {
  console.log("Bundled native CoreService is current.");
  process.exit(0);
}

mkdirSync(build, { recursive: true });
assertRuntimeStopped(destination);
const staging = mkdtempSync(join(build, "native-stage-"));
try {
  const operations = prepareNative(repository, staging);
  await prepareBrowserSdk(
    join(resources, "browser_sdk"),
    join(staging, "browser_sdk"),
    join(build, "browser-sdk"),
  );
  if (fingerprint() !== sourceHash)
    throw new Error(
      "CoreService sources changed while building. Rebuild before launch.",
    );
  writeReceipt(staging, sourceHash, operations, compiler);
  if (!verifyRuntime(staging, sourceHash))
    throw new Error("The prepared runtime is incomplete.");
  replaceGeneratedDirectory(staging, destination, dirname(destination), {
    beforeSwap: () => checkStudioUpdate(staging, destination),
    verifyInstalled: (installed) => {
      if (!verifyRuntime(installed, sourceHash) || fingerprint() !== sourceHash)
        throw new Error("The installed CoreService failed verification. Retaining the previous runtime.");
    },
  });
  console.log(
    "Prepared bundled native CoreService (" + operations + " operations).",
  );
} finally {
  rmSync(staging, { recursive: true, force: true });
}
