import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";
import test from "node:test";

const script = resolve(import.meta.dirname, "../../evals/runners/metrics.mjs");
const digest = "sha256:" + "a".repeat(64);
const version = "sha256:" + "d".repeat(64);
const privateValue = "do-not-export-this-marker";
const instant = (ms) => new Date(Date.UTC(2026, 11, 1) + ms).toISOString();

function store(t, { native = false, change } = {}) {
  const tmp = resolve(import.meta.dirname, "../../.dev/studio-client/tmp");
  mkdirSync(tmp, { recursive: true });
  const root = mkdtempSync(join(tmp, "offline metrics "));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const path = join(root, "run results.sqlite3");
  const db = new DatabaseSync(path);
  t.after(() => {
    if (db.isOpen) db.close();
  });
  db.exec(
    [
      "zeek_runs(id, session_id, snapshot_json)",
      "zeek_sessions(id, workspace_id, deleted_at)",
      "zeek_workspaces(id, deleted_at)",
      "zeek_events(sequence INTEGER PRIMARY KEY, type, committed_at, run_id, attempt_id, payload_json)",
      "zeek_attempts(id, kind, run_id, invocation_id, status, created_at, updated_at, snapshot_json)",
      "zeek_invocations(id, run_id, parent_id)",
      "zeek_usage_records(run_id, invocation_id, attempt_id, usage_json)",
      "zeek_contexts(id, ordinal, session_id, invocation_id, attempt_id, snapshot_json)",
      "zeek_messages(id, version, owner_session_id, invocation_id, attempt_id, role)",
      "zeek_message_versions(message_id, version, snapshot_json)",
      "zeek_processes(id, run_id, snapshot_json)",
      "zeek_run_inputs(id, run_id, snapshot_json)",
    ]
      .map((table) => "CREATE TABLE " + table)
      .join(";"),
  );
  function insert(table, ...values) {
    const stmt = db.prepare("INSERT INTO " + table + " VALUES (" + values.map(() => "?").join(",") + ")");
    stmt.run(...values.map((value) => (typeof value === "object" && value ? JSON.stringify(value) : value)));
  }
  const details = {
    reports: {
      acceptance: {
        required: true,
        report: { status: "passed", version, markdown: privateValue },
      },
    },
    ...(native ? { round: 1 } : { required_checks: ["acceptance"], snapshot: { digest } }),
  };
  const phase = {
    generation: 2,
    phase: "verify",
    status: "completed",
    details,
  };
  insert("zeek_sessions", "session", "workspace", null);
  insert("zeek_workspaces", "workspace", null);
  const run = {
    id: "run_1",
    generation: 2,
    phases: [phase],
    status: "succeeded",
    elapsed_ms: 2000,
  };
  insert("zeek_invocations", "i", "run_1", null);
  insert("zeek_invocations", "j", "run_1", "i");
  insert("zeek_invocations", "foreign", "another", null);
  if (native) {
    db.exec("CREATE TABLE zeek_verification_reviews(run_id, generation, version, document_json)");
    insert("zeek_verification_reviews", "run_1", 2, version, {
      version,
      snapshot_digest: digest,
      round: 1,
      status: "passed",
      run_id: "run_1",
    });
    db.exec("CREATE TABLE zeek_context_costs(context_id, system_tokens, tool_tokens, conversation_tokens)");
    insert("zeek_context_costs", "c", 2, 4, 10);
  }
  const attempt = (id, actor, start, end, first_output_ms, kind = "model") => {
    const output_performance = { duration_ms: end - start, first_output_ms };
    const data = { output_performance, error: { message: privateValue } };
    insert("zeek_attempts", id, kind, "run_1", actor, "succeeded", instant(start), instant(end), data);
  };
  attempt("a", "i", 0, 1000, 800);
  attempt("b", "j", 100, 900, 300);
  attempt("c", "i", 150, 300, null, "tool");
  insert("zeek_usage_records", "run_1", "i", "a", {
    input_tokens: 21,
    output_tokens: 0,
  });
  insert("zeek_usage_records", "run_1", "j", "b", {
    input_tokens: 0,
    output_tokens: -1,
  });
  insert("zeek_usage_records", "another", "foreign", "b", {
    input_tokens: 9999,
  });
  for (const [id, actor, call] of [
    ["c", "i", "a"],
    ["d", "j", "b"],
  ]) {
    insert("zeek_contexts", id, 1, "session", actor, call, {
      diagnostics: [
        {
          code: "context_token_estimate",
          details: { activity: privateValue, tool_tokens: 1 },
        },
      ],
    });
  }
  insert("zeek_events", null, "run.status", instant(0), "run_1", null, {
    status: "running",
  });
  insert("zeek_events", null, "tool.execution", instant(150), "run_1", "c", {
    tool_name: "read_file",
  });
  insert("zeek_events", null, "phase.change", instant(1800), "run_1", null, {
    ...phase,
    status: "failed",
  });
  insert("zeek_events", null, "run.finished", instant(2000), "run_1", null, {
    status: "succeeded",
  });
  insert("zeek_processes", "p", "run_1", {
    status: "exited",
    exit_code: 0,
    termination_reason: "interrupted",
  });
  insert("zeek_run_inputs", "s", "run_1", {
    kind: "steer",
    text: privateValue,
  });
  change?.({ db, insert, run, phase });
  insert("zeek_runs", "run_1", "session", run);
  db.close();
  return function exportRun(checks) {
    const args = [script, "--database", path, "--run-id", "run_1"];
    if (checks) {
      const file = join(root, privateValue + ".json");
      writeFileSync(
        file,
        JSON.stringify({
          format: "zeek.independent-checks/1",
          run_id: "run_1",
          generation: 2,
          snapshot_digest: digest,
          checks: [{ id: "case-1", scope: "boundary", result: "failed" }],
          ...checks,
        }),
      );
      args.push("--independent-checks", file);
    }
    const before = readFileSync(path);
    const result = spawnSync(process.execPath, args, {
      windowsHide: true,
      encoding: "utf8",
      timeout: 10_000,
    });
    assert.deepEqual(readFileSync(path), before);
    assert.doesNotMatch(result.stdout + result.stderr, new RegExp(privateValue));
    return result;
  };
}

function success({ stdout, stderr, status }) {
  assert.equal(status, 0, stderr);
  return JSON.parse(stdout);
}

test("selected run preserves historical usage, unknowns and command termination", (t) => {
  const result = success(store(t)());
  assert.equal(result.format, "zeek.evaluation/1");
  assert.deepEqual(result.tokens.input_tokens, {
    known_sum: 21,
    complete: true,
    unknown_attempts: 0,
  });
  assert.deepEqual(result.tokens.output_tokens, {
    known_sum: 0,
    complete: false,
    unknown_attempts: 1,
  });
  assert.deepEqual(result.requests.partial_usage.output_tokens, {
    known_sum: 0,
    reported_requests: 1,
  });
  assert.equal(result.requests.actor.child.requests, 1);
  assert.equal(result.requests.activity.unknown.requests, 2);
  assert.equal(result.requests.input_estimates.tool_tokens, 2);
  assert.deepEqual(result.processes, { count: 1, passed: 0, not_passed: 1 });
  assert.equal(result.steer_inputs, 1);
});

test("concurrent child generation and tools count as work even during a parent wait", (t) => {
  const report = success(store(t)());
  assert.equal(report.model_interval_union_ms, 1000);
  const timing = report.time_excluding_model_wait;
  assert.equal(timing.observed_wait_union_ms, 800);
  assert.equal(timing.parallel_work_during_wait_ms, 550);
  assert.equal(timing.deducted_wait_ms, 250);
  assert.equal(timing.net_elapsed_ms, 1750);
});

test("an interrupted or open interval cannot establish a net elapsed time", (t) => {
  const report = success(
    store(t, {
      change({ db }) {
        db.exec("DELETE FROM zeek_events WHERE type='run.finished'");
      },
    })(),
  );
  assert.equal(report.time_excluding_model_wait.net_elapsed_ms, null);
});

test("deduplicated retained argument rejections never count as new tools", (t) => {
  const result = success(
    store(t, {
      change({ insert }) {
        const block = {
          type: "tool_result",
          tool_name: "read_file",
          tool_call_id: "call",
          data: { native_invalid_tool_call: true },
        };
        insert("zeek_messages", "m", 1, "session", "i", "a", "tool");
        insert("zeek_message_versions", "m", 1, {
          content_blocks: [block, block],
        });
      },
    })(),
  );
  assert.deepEqual(result.tool_argument_rejections, {
    observed: true,
    count: 1,
    by_tool: { read_file: 1 },
  });
  assert.deepEqual(result.tool_attempts, { succeeded: 1 });
});

test("a recorded schema rejection without a dispatched operation counts once, unlike a denied tool", (t) => {
  const report = success(store(t, {
    native: true,
    change({ insert }) {
      for (const [id, message] of [
        ["bad", "The arguments do not satisfy this tool's schema."],
        ["denied", "This tool is unavailable in the current scope."],
      ]) {
        const call = { tool_name: "edit_file", tool_call_id: id, operation_id: null };
        insert("zeek_attempts", id, "tool", "run_1", "i", "failed", instant(2), instant(3), {
          tool_execution: call, error: { code: "tool_failed", message },
        });
        insert("zeek_messages", id, 1, "session", "i", id, "tool");
        const block = { type: "tool_result", ...call,
          data: { failed: true, tool: "unavailable", operation_id: null, status: "error" } };
        insert("zeek_message_versions", id, 1, { content_blocks: [block, block] });
      }
    },
  })());
  assert.deepEqual(report.tool_argument_rejections, { observed: true, count: 1, by_tool: { edit_file: 1 } });
  assert.deepEqual(report.tool_attempts, { succeeded: 1, failed: 2 });
});

for (const native of [true, false]) {
  test(
    (native ? "native" : "historical") + " observations bind to the current review, preserving first verdict",
    (t) => {
      const output = success(store(t, { native })({}));
      assert.equal(output.first_formal_pass, false);
      assert.equal(output.current_formal.passed, true);
      assert.deepEqual(output.independent_checks.failures_despite_formal_pass, {
        boundary: 1,
      });
      assert.equal(output.requests.input_estimates.tool_tokens, native ? 5 : 2);
    },
  );
}

test("a repaired native run reports its first scored failure even when only completion emitted a phase", (t) => {
  const run = store(t, {
    native: true,
    change({ db, phase, insert }) {
      db.exec("DELETE FROM zeek_events WHERE type='phase.change'; DELETE FROM zeek_verification_reviews");
      phase.details.round = 3;
      insert("zeek_events", null, "phase.change", instant(1800), "run_1", null, phase);
      const addReview = (round, status, next, marks, stamp) =>
        insert("zeek_verification_reviews", "run_1", 2, stamp, {
          run_id: "run_1", round, status, version: stamp, snapshot_digest: digest,
          observed_by: { role: "reviewer" }, decision: { next }, markdown: privateValue,
          receipt: { status, items: marks.map((mark) => ({ status: mark, requirement: privateValue })) },
        });
      addReview(3, "passed", "complete", ["passed", "passed"], version);
      addReview(1, "blocked", "collect_references", [], "sha256:" + "2".repeat(64));
      addReview(2, "failed", "repair_product", ["passed", "failed"], "sha256:" + "3".repeat(64));
    },
  });
  const output = success(run({}));
  assert.equal(output.first_formal_pass, false);
  assert.deepEqual(output.first_formal_verdict, { acceptance: "failed" });
  assert.equal(output.current_formal.passed, true);
  assert.deepEqual(output.scored_reviews.map((r) => [r.round, r.passed, r.total]), [[2, 1, 2], [3, 2, 2]]);
});

test("a prior scored review cannot cross an input revision or generation", (t) => {
  const run = store(t, {
    native: true,
    change({ db, phase, insert }) {
      db.exec("DELETE FROM zeek_events WHERE type='phase.change'; DELETE FROM zeek_verification_reviews");
      phase.details.round = 2;
      insert("zeek_events", null, "phase.change", instant(1800), "run_1", null, phase);
      for (const [generation, input, round] of [[1, 1, 1], [2, 0, 1], [2, 1, 2]]) {
        const status = round === 1 ? "failed" : "passed";
        const stamp = round === 2 ? version : "sha256:" + String(generation).repeat(64);
        insert("zeek_verification_reviews", "run_1", generation, stamp, {
          run_id: "run_1", round, status, version: stamp, input_revision: input, snapshot_digest: digest,
          observed_by: { role: "reviewer" }, decision: { next: round === 2 ? "complete" : "repair_product" },
          receipt: { status, items: [{ status }] },
        });
      }
    },
  });
  const output = success(run());
  assert.deepEqual(output.scored_reviews.map((r) => r.round), [2]);
  assert.equal(output.first_formal_pass, true);
});

test("superseded native review evidence cannot be attached to a newer snapshot", (t) => {
  const run = store(t, {
    native: true,
    change({ db }) {
      db.exec("UPDATE zeek_verification_reviews SET generation=1");
    },
  });
  assert.equal(run({}).status, 2);
});

test("an absent required report or superseded phase never becomes a passing grade", (t) => {
  const run = store(t, {
    change({ phase }) {
      phase.details.required_checks.push("tests");
    },
  });
  assert.equal(success(run()).current_formal.passed, false);
  const outdated = store(t, {
    change({ run }) {
      run.generation = 3;
    },
  });
  assert.equal(success(outdated()).current_formal, null);
});

test("mismatched observations and unstructured or oversized data fail without leaking fields", (t) => {
  const run = store(t);
  const observed = { id: "case", scope: "isolation", result: "passed" };
  for (const bad of [
    { generation: 1 },
    { snapshot_digest: "sha256:" + "0".repeat(64) },
    { run_id: "other" },
    { checks: [observed, observed] },
    { checks: [{ ...observed, origin: "model" }] },
    { note: privateValue },
    { note: privateValue.repeat(5000) },
  ]) {
    const result = run(bad);
    assert.equal(result.status, 2);
    assert.equal(result.stdout, "");
  }
});

test("deleted sessions cannot expose measurements", (t) => {
  const run = store(t, {
    change({ db }) {
      db.exec("UPDATE zeek_sessions SET deleted_at='deleted'");
    },
  });
  assert.equal(run().status, 2);
});

test("a no-output timeout excludes active wait only and never subtracts a suspension twice", (t) => {
  const report = success(
    store(t, {
      change({ db, insert }) {
        db.exec("DELETE FROM zeek_attempts WHERE id<>'a'; DELETE FROM zeek_events");
        const timeout = {
          error: { code: "model_timeout" },
          output_performance: {
            duration_ms: 1000,
            first_output_ms: null,
            observed_output_tokens: 0,
          },
        };
        db.prepare("UPDATE zeek_attempts SET status='failed',snapshot_json=?").run(JSON.stringify(timeout));
        for (const [at, status] of [
          [0, "running"],
          [200, "paused"],
          [600, "running"],
          [2000, "succeeded"],
        ]) {
          insert("zeek_events", null, "run.status", instant(at), "run_1", null, { status });
        }
      },
    })(),
  );
  assert.equal(report.time_excluding_model_wait.timeout_wait_attempts, 1);
  assert.equal(report.time_excluding_model_wait.deducted_wait_ms, 600);
});

test("absent first output does not become a zero-latency observation", (t) => {
  const report = success(
    store(t, {
      change({ db }) {
        db.exec("UPDATE zeek_attempts SET snapshot_json='{}' WHERE kind='model'");
      },
    })(),
  );
  assert.equal(report.time_excluding_model_wait.unmeasured_model_attempts, 2);
  assert.equal(report.time_excluding_model_wait.coverage_complete, false);
  assert.equal(report.time_excluding_model_wait.deducted_wait_ms, 0);
});

test("the cache fraction is available only for complete provider usage", (t) => {
  for (const estimated of [true, false]) {
    const report = success(
      store(t, {
        change({ db }) {
          const data = {
            input_tokens: 150,
            cache_read_tokens: 90,
            source: "provider",
            estimated,
          };
          db.prepare("UPDATE zeek_usage_records SET usage_json=?").run(JSON.stringify(data));
        },
      })(),
    );
    assert.equal(report.cache_read_fraction, estimated ? null : 0.6);
  }
});

test("an incomplete run keeps its public reason for waiting and its fix phase", (t) => {
  for (const status of ["waiting_input", "waiting_approval", "cancelling", "recovery_required"]) {
    const output = success(
      store(t, {
        change({ run }) {
          run.status = status;
          run.phases.push({ phase: "fix", generation: 2, iteration: 1, status: "started" });
        },
      })(),
    );
    assert.equal(output.status, status);
    assert.equal(output.phase_timings.at(-1).phase, "fix");
    assert.equal(output.time_excluding_model_wait.net_elapsed_ms, null);
  }
});
