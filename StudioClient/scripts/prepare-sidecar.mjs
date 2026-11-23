import { createHash } from "node:crypto";
import { spawnSync } from "node:child_process";
import {
  cpSync,
  existsSync,
  mkdirSync,
  readFileSync,
  readdirSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { dirname, join, resolve, sep } from "node:path";
import { prepareBrowserSdk } from "./prepare-browser-sdk.mjs";
import {
  assertRuntimeStopped,
  replaceGeneratedDirectory,
} from "./generated-directory.mjs";

const studio = resolve(import.meta.dirname, "..");
const core = resolve(studio, "../CoreService");
const build = resolve(studio, "../.dev/studio-client/cache/core-runtime");
const destination = join(studio, "desktop-resources/core-runtime");
const pythonVersion = "3.12.14";
if (process.platform !== "win32" || process.arch !== "x64") {
  throw new Error(
    "The bundled runtime currently supports Windows x64. Build another target explicitly before distributing it.",
  );
}
const target = "x86_64-pc-windows-msvc";

const bundledUv = join(core, ".tools/bootstrap/Scripts/uv.exe");
const uv = process.env.STUDIO_UV || (existsSync(bundledUv) ? bundledUv : "uv");
const env = {
  ...process.env,
  UV_CACHE_DIR: join(build, "uv-cache"),
  UV_PYTHON_INSTALL_DIR: join(build, "python"),
};
function run(command, args, cwd = studio, capture = false) {
  const result = spawnSync(command, args, {
    cwd,
    env,
    windowsHide: true,
    encoding: "utf8",
    stdio: capture ? "pipe" : "inherit",
  });
  if (result.error) throw result.error;
  if (result.status !== 0)
    throw new Error(
      `${command} failed (${result.status}): ${result.stderr || "see output above"}`,
    );
  return result.stdout?.trim();
}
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
function fingerprint() {
  const hash = createHash("sha256").update(pythonVersion).update(target);
  for (const file of [
    join(core, "uv.lock"),
    join(core, "pyproject.toml"),
    join(core, "build_backend.py"),
    ...walk(join(core, "src")),
    ...walk(join(studio, "sidecar")).filter(
      (file) => file.endsWith(".py") && !file.includes(`${sep}tests${sep}`),
    ),
    import.meta.filename,
    join(studio, "scripts/prepare-browser-sdk.mjs"),
    join(studio, "scripts/prepare-node-license.mjs"),
    join(studio, "scripts/prepare-provider-sdks.py"),
    join(studio, "scripts/generated-directory.mjs"),
  ]) {
    hash.update(file.slice(studio.length)).update(readFileSync(file));
  }
  return hash.digest("hex");
}
const marker = join(destination, "studio-runtime.json");
const sourceHash = fingerprint();
if (!process.argv.includes("--force") && existsSync(marker)) {
  const previous = JSON.parse(readFileSync(marker, "utf8"));
  if (
    previous.sourceHash === sourceHash &&
    existsSync(join(destination, "python.exe")) &&
    existsSync(join(destination, "Lib/site-packages/zeekagent/__init__.py"))
  ) {
    console.log("Bundled CoreService is current.");
    process.exit(0);
  }
}
mkdirSync(build, { recursive: true });
assertRuntimeStopped(destination);
const staging = join(build, "staging-runtime");
function removeGenerated(path, allowedRoot) {
  const absolute = resolve(path);
  if (!absolute.startsWith(resolve(allowedRoot) + sep))
    throw new Error(
      "Refusing to remove a path outside the generated directory.",
    );
  rmSync(absolute, { recursive: true, force: true });
}
removeGenerated(staging, build);
run(uv, ["python", "install", pythonVersion, "--no-bin", "--no-registry"]);
const managed = run(
  uv,
  ["python", "find", "--managed-python", pythonVersion],
  studio,
  true,
);
const pythonRoot = dirname(managed);
if (!existsSync(join(pythonRoot, "BUILD")))
  throw new Error("A relocatable python-build-standalone runtime is required.");
cpSync(pythonRoot, staging, {
  recursive: true,
  filter: (source) => !source.split(sep).includes("__pycache__"),
});
const python = join(staging, "python.exe");
const requirements = join(build, "requirements.txt");
run(
  uv,
  [
    "export",
    "--locked",
    "--no-dev",
    "--all-extras",
    "--no-emit-project",
    "--output-file",
    requirements,
  ],
  core,
  true,
);
run(uv, [
  "pip",
  "install",
  "--python",
  python,
  "--target",
  join(staging, "Lib/site-packages"),
  "--require-hashes",
  "-r",
  requirements,
]);
const wheels = join(build, "wheels");
removeGenerated(wheels, build);
run(uv, ["build", "--wheel", "--out-dir", wheels], core, true);
const wheel = readdirSync(wheels).find((name) => name.endsWith(".whl"));
if (!wheel) throw new Error("CoreService wheel was not generated.");
run(uv, [
  "pip",
  "install",
  "--python",
  python,
  "--target",
  join(staging, "Lib/site-packages"),
  "--no-deps",
  join(wheels, wheel),
]);
cpSync(join(studio, "sidecar/studio_core.py"), join(staging, "studio_core.py"));
run(python, [
  "-I",
  join(studio, "scripts/prepare-provider-sdks.py"),
  join(staging, "provider-sdk-bundle"),
  join(build, "provider-wheels"),
]);
await prepareBrowserSdk(
  join(core, "src/builtin/browser_sdk"),
  join(staging, "Lib/site-packages/zeekagent/builtin/browser_sdk"),
  join(build, "browser-sdk"),
  python,
);
cpSync(
  join(studio, "sidecar/studio_provider_runtime.py"),
  join(staging, "studio_provider_runtime.py"),
);
for (const script of [
  "studio_supervisor.py",
  "studio_browser_worker.py",
  "studio_monitor.py",
  "studio_sdk_rebase.py",
])
  cpSync(join(studio, "sidecar", script), join(staging, script));
run(python, [
  "-I",
  "-c",
  [
    "import zeekagent, uvicorn, win32job, docker, langgraph, fastmcp",
    "from zeekagent.modules.service.api.app import create_app",
    "print('Bundled CoreService imports verified.')",
  ].join("; "),
]);
if (fingerprint() !== sourceHash) {
  throw new Error(
    "CoreService sources changed during preparation. Rebuild before launching.",
  );
}

writeFileSync(
  join(staging, "studio-runtime.json"),
  JSON.stringify(
    {
      python: pythonVersion,
      target,
      sourceHash,
      coreWheel: wheel,
    },
    null,
    2,
  ) + "\n",
);
mkdirSync(dirname(destination), { recursive: true });
replaceGeneratedDirectory(
  staging,
  destination,
  join(studio, "desktop-resources"),
);
console.log(`Prepared bundled CoreService: ${destination}`);
