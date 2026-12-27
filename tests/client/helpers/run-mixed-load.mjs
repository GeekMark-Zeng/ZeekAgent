// Interactive desktop probe sharing the native history and large-diff seed.
import { spawn } from "node:child_process";
import { DatabaseSync } from "node:sqlite";
import { once } from "node:events";
import {
  mkdtemp,
  mkdir,
  readFile,
  writeFile,
  copyFile,
} from "node:fs/promises";
import { resolve, join } from "node:path";
import { createHash, randomUUID } from "node:crypto";
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";
import { startMixedModel } from "./mixed-load-model.mjs";
import { assertMixedResponsiveness } from "./mixed-load-verdict.mjs";
import { seed } from "../../benchmarks/studio.mjs";
import { environment } from "../../benchmarks/native-service.mjs";

const studio = resolve(import.meta.dirname, "../../..");
const base = resolve(studio, ".dev/studio-client/tmp");
await mkdir(base, { recursive: true });
const root = await mkdtemp(join(base, "native-mixed-"));
const reports = resolve(
  studio,
  ".dev/studio-client/reports/mixed-load",
);
await mkdir(reports, { recursive: true });
await writeFile(join(reports, "active.json"), JSON.stringify({ root }));
const model = await startMixedModel();
const cycles = Number(process.env.STUDIO_MIXED_CYCLES || 12);
const label = process.env.STUDIO_MIXED_LABEL || "latest";
if (!/^[a-z0-9-]+$/.test(label)) throw new Error("Invalid report label.");
let electron;
let endpoint;
let runs = [];
let lastCommand = "";
const errors = [];
const record = {
  root,
  started: new Date().toISOString(),
  tasks: [],
  errors,
  model: model.metrics,
  cycles,
  maxRunning: 0,
};
async function sources(fixture) {
  return Promise.all(
    fixture.tasks.map(async (session) =>
      createHash("sha256")
        .update(
          await readFile(join(root, "projects", session.title, "index.html")),
        )
        .digest("hex"),
    ),
  );
}
async function request(path, body, version) {
  const response = await fetch(endpoint + "/api/v1" + path, {
    method: body === undefined ? "GET" : "POST",
    headers: {
      "content-type": "application/json",
      "idempotency-key": randomUUID(),
      ...(version ? { "if-match": '"' + version + '"' } : {}),
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const value = await response.json();
  if (!response.ok) throw new Error(path + ": " + JSON.stringify(value));
  return value;
}
try {
  await seed(root, model.endpoint);
  const db = new DatabaseSync(join(root, "profile/core-dev/native.sqlite3"), { readOnly: true });
  let fixture;
  try {
    const [history, ...tasks] = db.prepare(
      "SELECT s.id, w.display_name AS title, s.permission_level, r.id AS run " +
      "FROM zeek_sessions s JOIN zeek_workspaces w ON w.id=s.workspace_id " +
      "JOIN zeek_runs r ON r.session_id=s.id ORDER BY w.display_name",
    ).all();
    assert.equal(history.title, "Mixed load - long history");
    assert.equal(tasks.length, 5);
    assert.ok(tasks.every((task) => task.permission_level === "workspace_readonly"));
    fixture = { history, diff_run: history.run, tasks, history_messages: 481, diff_rows: 80000 };
  } finally {
    db.close();
  }
  const page = await readFile(join(import.meta.dirname, "../../benchmarks/animation.html"));
  for (const [i, session] of fixture.tasks.entries()) {
    assert.equal(session.title, "Mixed load - task " + (i + 1));
    await writeFile(join(root, "projects", session.title, "index.html"), page, { flag: "wx" });
  }
  await writeFile(join(root, "fixture.json"), JSON.stringify(fixture), { flag: "wx" });
  record.fixture = fixture;
  record.originalSources = await sources(fixture);
  const env = {
    ...environment(),
    STUDIO_MIXED_ROOT: root,
    STUDIO_PROFILE_DIR: join(root, "profile"),
    ZEEK_USER_HOME: join(root, "home"),
    STUDIO_DEV_SERVER: "0",
    STUDIO_MIXED_ENTRY: join(studio, "dist-desktop/main.cjs"),
  };
  electron = spawn(
    join(studio, "node_modules/electron/dist/electron.exe"),
    [join(import.meta.dirname, "mixed-load-app.cjs")],
    {
      cwd: studio,
      env,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe", "ipc"],
    },
  );
  electron.stderr.on("data", (data) => {
    void writeFile(join(root, "electron-stderr.log"), data, { flag: "a" });
  });
  electron.stdout.resume();
  await once(electron, "message", { signal: AbortSignal.timeout(45000) });
  electron.send({ action: "endpoint" });
  const [connection] = await once(electron, "message", {
    signal: AbortSignal.timeout(45000),
  });
  endpoint = connection.endpoint
    ? new URL(connection.endpoint).origin
    : undefined;
  if (!endpoint)
    throw new Error("Managed CoreService did not publish its endpoint.");
  await request("/health");
  record.endpoint = endpoint;
  await writeFile(
    join(root, "run-state.json"),
    JSON.stringify(record, null, 2),
  );
  console.log(
    JSON.stringify({
      root,
      endpoint,
      history: fixture.history.id,
      ready: true,
    }),
  );
  const finishBy = Date.now() + 15 * 60 * 1000;
  while (Date.now() < finishBy && electron.exitCode === null) {
    const source = await readFile(join(root, "command.json"), "utf8").catch(
      () => "",
    );
    if (source && source !== lastCommand) {
      lastCommand = source;
      const command = JSON.parse(source);
      if (command.action === "phase") electron.send(command);
      if (command.action === "start") {
        runs = await Promise.all(
          fixture.tasks.map((session, index) =>
            request("/sessions/" + session.id + "/turns", {
              input: {
                content_blocks: [
                  {
                    type: "text",
                    text:
                      "MIXED_LOAD_" +
                      index +
                      ": Read-only: perform " +
                      cycles +
                      " browser observation cycles on index.html. " +
                      "Verify trusted keyboard/click input, local storage, continuous animation, " +
                      "clean context isolation " +
                      "and denied external network access. Save screenshots and report the observed receipts. " +
                      "Do not modify source files.",
                  },
                ],
              },
            }),
          ),
        );
        record.runs = runs;
        electron.send({ action: "phase", name: "mixed-running" });
        console.log("Started five real read-only browser tasks.");
      }
      if (command.action === "cancel" || command.action === "resume") {
        const run = await request("/runs/" + runs[command.index || 0].run_id);
        const before = await request(
          "/runs/" + run.id + "/operations?limit=100",
        );
        const body = {
          expected_version: run.version,
          expected_generation: run.generation,
        };
        if (command.action === "resume")
          Object.assign(body, {
            checkpoint_ref: run.checkpoint_ref,
            action: "continue",
          });
        await request(
          "/runs/" + run.id + "/" + command.action,
          body,
          run.version,
        );
        (record.controls ||= []).push({
          action: command.action,
          run: run.id,
          before,
        });
      }
      if (command.action === "finish") break;
    }
    if (runs.length) {
      if (model.metrics.holding && !record.recovery) {
        const current = await request("/runs/" + runs[0].run_id);
        const before = await request(
          "/runs/" + current.id + "/operations?limit=100",
        );
        const started = performance.now();
        await request(
          "/runs/" + current.id + "/cancel",
          {
            expected_version: current.version,
            expected_generation: current.generation,
          },
          current.version,
        );
        record.recovery = {
          before: before.items,
          cancelRequestMs: performance.now() - started,
        };
        const deadline = Date.now() + 30000;
        let paused;
        do {
          await sleep(200);
          paused = await request("/runs/" + current.id);
        } while (
          ["running", "cancelling"].includes(paused.status) &&
          Date.now() < deadline
        );
        model.release();
        assert.equal(paused.status, "cancelled", JSON.stringify(paused));
        assert.equal(paused.checkpoint_sync, "confirmed");
        await request(
          "/runs/" + paused.id + "/resume",
          {
            expected_version: paused.version,
            expected_generation: paused.generation,
            checkpoint_ref: paused.checkpoint_ref,
            action: "continue",
          },
          paused.version,
        );
        record.recovery.resumed = true;
      }
      record.tasks = await Promise.all(
        runs.map(async (value) => {
          const run = await request("/runs/" + value.run_id);
          return {
            id: run.id,
            status: run.status,
            checkpoint_sync: run.checkpoint_sync,
            version: run.version,
            reason: run.reason,
            error: run.error,
          };
        }),
      );
      record.maxRunning = Math.max(
        record.maxRunning,
        record.tasks.filter((task) => task.status === "running").length,
      );
    }
    await writeFile(
      join(root, "run-state.json"),
      JSON.stringify(record, null, 2),
    );
    await sleep(1500);
  }
  if (runs.length) {
    record.processes = await Promise.all(
      runs.map((run) =>
        request("/runs/" + run.run_id + "/processes?limit=100"),
      ),
    );
    record.finalSources = await sources(fixture);
    if (record.recovery) {
      const after = await request(
        "/runs/" + runs[0].run_id + "/operations?limit=100",
      );
      record.recovery.after = after.items;
      record.recovery.completedOperationsPreserved = record.recovery.before
        .filter((operation) => operation.status === "succeeded")
        .every((operation) =>
          after.items.some(
            (value) =>
              value.id === operation.id &&
              value.action_digest === operation.action_digest &&
              value.status === "succeeded" &&
              JSON.stringify(value.result) === JSON.stringify(operation.result),
          ),
        );
    }
    if (process.env.STUDIO_MIXED_ENFORCE === "1") {
      assert.equal(record.maxRunning, 5);
      assert(
        record.tasks.every(
          (task) =>
            task.status === "succeeded" && task.checkpoint_sync === "confirmed",
        ),
      );
      for (const page of record.processes) {
        assert.equal(page.items.length, cycles);
        assert(
          page.items.every(
            (process) =>
              process.exit_code === 0 &&
              process.termination_reason === "completed",
          ),
        );
      }
      assert.deepEqual(record.finalSources, record.originalSources);
      assert.deepEqual(model.metrics.errors, []);
      if (record.recovery)
        assert.equal(record.recovery.completedOperationsPreserved, true);
    }
  }
} catch (error) {
  errors.push(String(error));
  console.error(error);
} finally {
  model.release();
  if (electron?.connected) {
    electron.send({ action: "finish" });
    await once(electron, "exit", { signal: AbortSignal.timeout(45000) }).catch(
      () => electron.kill(),
    );
  }
  await model.close();
  if (process.env.STUDIO_MIXED_ENFORCE === "1") {
    try {
      assertMixedResponsiveness(
        JSON.parse(await readFile(join(root, "performance.json"), "utf8")),
      );
      record.responsivenessPassed = true;
    } catch (error) {
      errors.push(String(error));
    }
  }
  record.finished = new Date().toISOString();
  await writeFile(
    join(root, "run-state.json"),
    JSON.stringify(record, null, 2),
  );
  await copyFile(
    join(root, "run-state.json"),
    join(reports, label + "-state.json"),
  );
  await copyFile(
    join(root, "performance.json"),
    join(reports, label + "-performance.json"),
  ).catch(() => {});
}
if (errors.length) process.exitCode = 1;
