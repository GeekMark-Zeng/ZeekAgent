// Run after desktop:pack with ZEEK_STUDIO_HISTORY=1. Uses only synthetic legacy workspaces.
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";

const root = resolve(import.meta.dirname, "../..");
const project = resolve(process.env.ZEEK_HISTORY_BUILD || root);
const staging = join(root, ".dev/studio-client/tmp");
const binary = (name) => join(project, "desktop-resources/core-runtime", "zeekagent-" + name + ".exe");

function checksum(root) {
  const hash = createHash("sha256");
  for (const name of readdirSync(root, { recursive: true, withFileTypes: true })
    .filter((row) => row.isFile())
    .map((row) => join(row.parentPath, row.name))
    .sort()) {
    hash.update(name);
    hash.update(readFileSync(name));
  }
  return hash.digest("hex");
}

function invoke(program, args) {
  const result = spawnSync(program, args, { cwd: root, windowsHide: true, encoding: "utf8", timeout: 90000 });
  assert.equal(result.status, 0, result.error?.message || result.stderr);
  return JSON.parse(result.stdout.trim());
}

async function exercise(data, phase, review, scenario) {
  const server = spawn(binary("server"), ["--review-sha256", review, "--data-dir", data, "--port", "0"], {
    cwd: root,
    windowsHide: true,
    stdio: ["ignore", "pipe", "inherit"],
  });
  const closed = once(server, "close");
  const timer = new AbortController();
  try {
    const stdout = createInterface({ input: server.stdout });
    const [ready] = await Promise.race([
      once(stdout, "line"),
      closed.then(() => assert.fail("Inspection server stopped before readiness")),
      delay(20000, undefined, { signal: timer.signal }).then(() => assert.fail("Inspection startup timed out")),
    ]);
    assert.match(ready, /^STUDIO_CORE_READY /);
    const detail = JSON.parse(ready.slice(ready.indexOf(" ") + 1));
    assert.equal(detail.pid, server.pid);
    assert.equal(detail.read_only, true);
    assert.match(detail.endpoint, /^http:\/\/127\.0\.0\.1:\d+$/);
    mkdirSync(phase);
    writeFileSync(join(phase, "connection.json"), JSON.stringify({ mode: "external", endpoint: detail.endpoint }));
    const env = {
      ...process.env,
      STUDIO_PROFILE_DIR: phase,
      ZEEK_HISTORY_SAMPLE: scenario,
      ZEEK_HISTORY_BUILD: project,
    };
    for (const key of ["STUDIO_STATE_IMPORT", "STUDIO_DEV_SERVER", "ELECTRON_RUN_AS_NODE"]) delete env[key];
    const result = spawnSync(
      join(root, "node_modules/electron/dist/electron.exe"),
      [join(root, "tests/client/helpers/history-review.cjs")],
      { cwd: root, env, encoding: "utf8", timeout: 90000, windowsHide: true },
    );
    assert.equal(result.status, 0, result.error?.message || result.stderr);
    const audit = JSON.parse(readFileSync(join(phase, "audit.json"), "utf8"));
    assert(audit.ok, audit.problem);
    return audit.requests;
  } finally {
    timer.abort();
    if (server.exitCode === null) server.kill();
    await closed;
  }
}

for (const scenario of ["note", "managed"]) {
  test(
    "the Studio history reader preserves a sealed " + scenario + " profile",
    {
      skip: process.env.ZEEK_STUDIO_HISTORY !== "1" || process.platform !== "win32",
    },
    async (context) => {
      mkdirSync(staging, { recursive: true });
      const directory = mkdtempSync(join(staging, "history-live-"));
      context.diagnostic("Synthetic evidence in " + directory);
      const source = join(directory, "source");
      const target = join(directory, "review");
      const capture = invoke(join(root, ".venv/Scripts/python.exe"), [
        "-B",
        "tests/compatibility/rust_history/profile.py",
        source,
        ...(scenario === "managed" ? ["managed"] : []),
      ]);
      const report = invoke(binary("migrate"), [
        "import",
        "--package",
        join(source, "package"),
        "--target",
        target,
        "--manifest-sha256",
        capture.manifest_sha256,
      ]);
      assert.equal(report.stage, "review");
      const before = checksum(target);
      const requests = await exercise(
        target,
        join(directory, "inspection-" + scenario),
        report.review_sha256,
        scenario,
      );
      assert.equal(checksum(target), before);
      context.diagnostic(requests.length + " successful read-only requests, candidate unchanged");
    },
  );
}
