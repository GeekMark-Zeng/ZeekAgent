// Opt-in Windows interaction test. Model traffic and daily profiles are unnecessary.
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { existsSync, lstatSync, mkdirSync, mkdtempSync, realpathSync, rmSync } from "node:fs";
import { dirname, isAbsolute, join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { checkedDirectory } from "../archives/inputs.mjs";
import { produce, unchanged } from "./fixtures.mjs";

const repository = resolve(import.meta.dirname, "../../..");
const executable = "zeekagent-browser-worker.exe";
const flags = ["--offline", "--locked", ...(process.env.ZEEK_RELEASE === "1" ? ["--release"] : [])];

function cargo(args, extra = {}) {
  const allowed = new Set([
    "APPDATA",
    "CARGO_HOME",
    "CARGO_TARGET_DIR",
    "COMSPEC",
    "HOMEDRIVE",
    "HOMEPATH",
    "INCLUDE",
    "LIB",
    "LIBPATH",
    "LOCALAPPDATA",
    "NUMBER_OF_PROCESSORS",
    "PATH",
    "PATHEXT",
    "PROCESSOR_ARCHITECTURE",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "RUSTUP_HOME",
    "RUSTUP_TOOLCHAIN",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "USERDOMAIN",
    "USERNAME",
    "USERPROFILE",
    "WINDIR",
  ]);
  const env = Object.fromEntries(Object.entries(process.env).filter(([key]) => allowed.has(key.toUpperCase())));
  const result = spawnSync("cargo", args, {
    cwd: repository,
    windowsHide: true,
    encoding: "utf8",
    maxBuffer: 32 * 1024 * 1024,
    stdio: ["ignore", "pipe", "inherit"],
    env: { ...env, ...extra },
  });
  if (result.error) throw result.error;
  if (result.status !== 0) {
    process.stderr.write(result.stdout);
    throw new Error("Native browser replay failed");
  }
  return result.stdout;
}

function worker() {
  let root = process.env.ZEEK_TEST_NATIVE_RUNTIME;
  if (!root) {
    const output = cargo([
      "build",
      ...flags,
      "-p",
      "zeekagent-supervisor",
      "--bin",
      "zeekagent-browser-worker",
      "--message-format=json-render-diagnostics",
    ]);
    const binaries = output
      .split(/\r?\n/)
      .filter(Boolean)
      .map((row) => JSON.parse(row))
      .filter(
        (item) =>
          item.reason === "compiler-artifact" && item.target.name === "zeekagent-browser-worker" && item.executable,
      );
    assert.equal(binaries.length, 1, "Expected a single native browser worker");
    root = dirname(binaries[0].executable);
  }
  assert.ok(isAbsolute(root), "The selected native runtime must be absolute");
  const path = join(checkedDirectory(root), executable);
  const info = lstatSync(path);
  assert.ok(
    info.isFile() && !info.isSymbolicLink() && realpathSync(path) === path && info.size > 0,
    "Missing or redirected browser supervisor",
  );
  return root;
}

function testMethod(env, pkg, suite, method) {
  const stdout = cargo(["test", ...flags, "-p", pkg, "--test", suite, "--", "--ignored", "--exact", method], env);
  assert.ok(stdout.includes("1 passed; 0 failed"), "Rust did not execute " + method);
}

function workspace() {
  let here = checkedDirectory(repository);
  for (const part of [".dev", "studio-client", "tmp", "verification-replay"]) {
    here = join(here, part);
    if (!existsSync(here)) mkdirSync(here);
    checkedDirectory(here);
  }
  return here;
}

function run(project, { reference, archive }) {
  const base = workspace();
  const temporary = mkdtempSync(join(base, "sample-"));
  try {
    const batch = produce(temporary, { project, archive, reference });
    const env = {
      ZEEK_ARCHIVE_REPLAY: temporary,
      ZEEK_REPLAY_SOURCE: batch.source,
      ZEEK_TEST_NATIVE_RUNTIME: worker(),
      GIT_CEILING_DIRECTORIES: temporary,
      ZEEK_USER_HOME: join(temporary, "home"),
    };
    const controls = project === "controls";
    testMethod(
      env,
      "zeekagent-api",
      "browser_electron",
      controls ? "reference_fault_controls" : "sealed_browser_replay",
    );
    unchanged(temporary, batch);
    if (!controls) testMethod(env, "zeekagent-verification", "paired", "verify_original_observations");
    unchanged(temporary, batch);
    return {
      project,
      source: batch.source,
      scenarios: batch.scenarios,
      ...(controls ? { detected_faults: ["duplicate_touch", "lost_pause"] } : { verified: project === "tide" ? 8 : 2 }),
    };
  } finally {
    assert.equal(dirname(checkedDirectory(temporary)), base);
    rmSync(temporary, { recursive: true, maxRetries: 12, retryDelay: 200 });
  }
}

function main() {
  const { values } = parseArgs({
    options: {
      project: { type: "string", default: "all" },
      archive: { type: "string" },
      reference: { type: "boolean" },
      help: { type: "boolean" },
    },
  });
  if (values.help) {
    console.log(
      "node tests/compatibility/browser/replay.mjs [--project tide|lumen|all] [--archive ROOT | --reference]",
    );
    console.log(
      "Archive mode requires --archive or ZEEK_NATIVE_ARCHIVE_ROOT. Reference results never count as archive results.",
    );
    return;
  }
  assert.equal(process.platform, "win32", "Requires Windows, local Electron and the native browser worker.");
  const { project, reference = false } = values;
  assert.ok(["tide", "lumen", "all"].includes(project), "Expected --project tide, lumen or all.");
  assert.ok(!reference || !values.archive, "Choose either archive mode or reference mode.");
  const selected =
    values.archive ??
    process.env.ZEEK_NATIVE_ARCHIVE_ROOT ??
    (project === "tide" ? process.env.ZEEK_TIDE_P4_ROOT : undefined);
  assert.ok(
    reference || selected,
    "Provide --archive ROOT or explicitly use --reference for non-historical observations.",
  );
  const archive = reference ? undefined : checkedDirectory(resolve(selected));
  if (reference) console.log("Reference programs only. No historical delivery will be evaluated.");
  const projects = project === "all" ? ["tide", "lumen"] : [project];
  if (reference && projects.includes("tide")) projects.push("controls");
  for (const name of projects) console.log(JSON.stringify(run(name, { reference, archive })));
}

if (import.meta.main) main();
