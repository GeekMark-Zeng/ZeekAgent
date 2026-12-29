// Only aggregate fields cross the read-only SQLite boundary. No live service, settings or default profile.
import { closeSync, fstatSync, lstatSync, openSync, readSync } from "node:fs";
import { resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { parseArgs } from "node:util";

import { elapsed } from "../scoring/elapsed.mjs";
import { external, formal, scoredReviews } from "../scoring/observations.mjs";
import { usage } from "../scoring/requests.mjs";

const runStates = [
  "queued",
  "running",
  "succeeded",
  "cancelled",
  "failed",
  "paused",
  "waiting_input",
  "waiting_approval",
  "cancelling",
  "recovery_required",
];
const attemptStates = ["succeeded", "cancelled", "failed", "running", "interrupted", "skipped", "blocked"];
const toolNames = [
  "read",
  "write",
  "edit",
  "run",
  "read_file",
  "write_file",
  "edit_file",
  "list_directory",
  "search_files",
  "run_shell",
  "run_browser",
  "run_validation",
  "run_command",
  "read_process",
  "wait_process",
  "stop_process",
  "report_to_coordinator",
  "submit_verification",
  "wait_agent_tasks",
  "spawn_agent_task",
  "manage_context",
];
const phaseNames = ["context", "intent", "execute", "verify", "fix", "response"];
const clocks = [
  "wall_ms",
  "span_ms",
  "suspended_ms",
  "model_ms",
  "tool_ms",
  "overlap_ms",
  "unattributed_ms",
  "model_calls",
  "tool_calls",
  "cycle_count",
];

function pathOf(file) {
  if (!file || file.startsWith("//") || file.startsWith("\\\\") || file.startsWith("file:")) throw new Error();
  const path = resolve(file);
  if (!lstatSync(path).isFile()) throw new Error();
  return path;
}

function readChecks(file) {
  if (file === undefined) return null;
  const fd = openSync(pathOf(file), "r");
  try {
    const limit = 65536;
    if (!fstatSync(fd).isFile() || fstatSync(fd).size > limit) throw new Error();
    const buffer = Buffer.alloc(limit + 1);
    let length = 0;
    while (length <= limit) {
      const read = readSync(fd, buffer, length, buffer.length - length, length);
      if (read === 0) return buffer.subarray(0, length);
      length += read;
    }
    throw new Error();
  } finally {
    closeSync(fd);
  }
}

function tally(items, field, names) {
  const groups = Object.groupBy(items, (item) => (names.includes(item[field]) ? item[field] : "unknown"));
  return Object.fromEntries(Object.entries(groups).map(([name, rows]) => [name, rows.length]));
}

function table(db, name) {
  return !!db.prepare("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?").get(name);
}

function readAttempts(db, id) {
  const costs = table(db, "zeek_context_costs");
  const rows = db
    .prepare(
      `
    SELECT a.id, a.kind, a.status, a.created_at, a.updated_at, i.parent_id IS NOT NULL AS child, u.usage_json,
      json_extract(a.snapshot_json, '$.output_performance') AS performance,
      json_extract(a.snapshot_json, '$.error.code') AS error_code,
      json_extract(a.snapshot_json, '$.tool_execution.tool_name') AS tool_name
    FROM zeek_attempts a
    JOIN zeek_invocations i ON i.id=a.invocation_id AND i.run_id=a.run_id
    LEFT JOIN zeek_usage_records u ON u.attempt_id=a.id AND u.run_id=a.run_id AND u.invocation_id=i.id
    WHERE a.run_id=? AND a.kind IN ('model','tool')`,
    )
    .all(id);
  const estimates = new Map();
  for (const row of db
    .prepare(
      `
    SELECT c.attempt_id, (SELECT json_extract(d.value,'$.details')
      FROM json_each(c.snapshot_json,'$.diagnostics') d
      WHERE json_extract(d.value,'$.code')='context_token_estimate' ORDER BY d.key DESC LIMIT 1) AS details
      ${costs ? ", x.system_tokens, x.tool_tokens, x.conversation_tokens" : ""}
    FROM zeek_attempts a
    JOIN zeek_runs r ON r.id=a.run_id
    JOIN zeek_contexts c ON c.attempt_id=a.id AND c.session_id=r.session_id AND c.invocation_id=a.invocation_id
    ${costs ? "LEFT JOIN zeek_context_costs x ON x.context_id=c.id" : ""}
    WHERE a.run_id=? AND a.kind='model' ORDER BY c.ordinal`,
    )
    .iterate(id)) {
    const estimate = JSON.parse(row.details ?? "{}");
    for (const key of ["system_tokens", "tool_tokens", "conversation_tokens"]) {
      if (row[key] != null) estimate[key] = row[key];
    }
    estimates.set(row.attempt_id, estimate);
  }
  const tools = new Map();
  for (const row of db
    .prepare(
      `
    SELECT attempt_id, json_extract(payload_json,'$.tool_name') AS name
    FROM zeek_events WHERE run_id=? AND type='tool.execution' AND attempt_id IS NOT NULL ORDER BY sequence`,
    )
    .iterate(id)) {
    if (row.name) tools.set(row.attempt_id, row.name);
  }
  return rows.map((row) => ({
    ...row,
    output_performance: JSON.parse(row.performance ?? "{}"),
    tool_name: row.tool_name ?? tools.get(row.id),
    estimate: estimates.get(row.id) ?? {},
    usage: JSON.parse(row.usage_json ?? "{}"),
  }));
}

function rejections(db, id) {
  if (!table(db, "zeek_message_versions") || !table(db, "zeek_messages")) {
    return { observed: false, count: null, by_tool: {} };
  }
  const rows = db
    .prepare(
      `
    SELECT min(json_extract(b.value,'$.tool_name')) AS name
    FROM zeek_invocations i JOIN zeek_runs r ON r.id=i.run_id
    JOIN zeek_messages m ON m.invocation_id=i.id AND m.owner_session_id=r.session_id
    JOIN zeek_message_versions v ON v.message_id=m.id AND v.version=m.version
    LEFT JOIN zeek_attempts a ON a.id=m.attempt_id AND a.run_id=i.run_id AND a.invocation_id=i.id
    JOIN json_each(v.snapshot_json,'$.content_blocks') b
    WHERE i.run_id=? AND m.role='tool' AND json_extract(b.value,'$.type')='tool_result'
      AND (json_type(b.value,'$.data.native_invalid_tool_call')='true' OR (
        -- Earlier native versions recorded a schema refusal as a failed, undispatched attempt.
        a.kind='tool' AND a.status='failed'
        AND json_extract(b.value,'$.data.tool')='unavailable'
        AND json_type(b.value,'$.data.failed')='true' AND json_type(b.value,'$.data.operation_id')='null'
        AND json_extract(a.snapshot_json,'$.error.code')='tool_failed'
        AND json_extract(a.snapshot_json,'$.error.message')='The arguments do not satisfy this tool''s schema.'
        AND json_type(a.snapshot_json,'$.tool_execution.operation_id')='null'
        AND json_extract(a.snapshot_json,'$.tool_execution.tool_call_id')=json_extract(b.value,'$.tool_call_id')
        AND json_extract(a.snapshot_json,'$.tool_execution.tool_name')=json_extract(b.value,'$.tool_name')
      ))
      AND json_type(b.value,'$.tool_call_id')='text'
    GROUP BY m.invocation_id, m.attempt_id, json_extract(b.value,'$.tool_call_id')`,
    )
    .all(id);
  return {
    observed: true,
    count: rows.length,
    by_tool: tally(rows, "name", toolNames),
  };
}

function reviews(db, id) {
  if (!table(db, "zeek_verification_reviews")) return [];
  return db
    .prepare(
      `
    SELECT v.generation, v.version, json_extract(document_json,'$.version') AS document_version,
      json_extract(document_json,'$.snapshot_digest') AS digest, json_extract(document_json,'$.round') AS round,
      json_extract(document_json,'$.status') AS status, json_extract(document_json,'$.input_revision') AS input_revision,
      json_extract(document_json,'$.requirement_key') AS requirement_key,
      json_extract(document_json,'$.decision.next') AS decision,
      json_extract(document_json,'$.observed_by.role') AS role,
      json_extract(document_json,'$.receipt.status') AS receipt_status,
      json_array_length(document_json,'$.receipt.items') AS total,
      (SELECT count(*) FROM json_each(document_json,'$.receipt.items') i
        WHERE CASE WHEN i.type='object' THEN json_extract(i.value,'$.status')='passed' ELSE 0 END) AS passed
    FROM zeek_verification_reviews v
    WHERE v.run_id=? AND json_extract(document_json,'$.run_id')=v.run_id`,
    )
    .all(id);
}

// Select review metadata only. Full reports may include user prompts and workspace file bodies.
function phases(db, id, events) {
  const source = events
    ? `
    SELECT sequence AS ordinal, payload_json AS phase FROM zeek_events
    WHERE type='phase.change' AND run_id=? AND json_extract(payload_json,'$.phase')='verify'`
    : "SELECT p.key AS ordinal, p.value AS phase FROM zeek_runs r, json_each(r.snapshot_json,'$.phases') p WHERE r.id=?";
  return db
    .prepare(
      `
    WITH records AS (${source})
    SELECT json_extract(phase,'$.phase') AS phase, json_extract(phase,'$.generation') AS generation,
      json_extract(phase,'$.status') AS status, json_extract(phase,'$.iteration') AS iteration,
      json_extract(phase,'$.details.timing') AS timing,
      json_extract(phase,'$.details.verification_executor') AS verification_executor,
      json_extract(phase,'$.details.verification_policy.strategy') AS strategy,
      json_extract(phase,'$.details.required_checks') AS required_checks,
      json_extract(phase,'$.details.snapshot.digest') AS digest, json_extract(phase,'$.details.round') AS round,
      (SELECT json_group_object(p.key, json_object(
        'required',json_type(p.value,'$.required')='true',
        'report',json_object('version',json_extract(p.value,'$.report.version'),
          'status',json_extract(p.value,'$.report.status')))) FROM json_each(phase,'$.details.reports') p) AS reports
    FROM records ORDER BY ordinal`,
    )
    .all(id)
    .map((row) => {
      const reports = JSON.parse(row.reports);
      for (const report of Object.values(reports)) report.required = report.required === 1;
      return {
        phase: row.phase,
        status: row.status,
        generation: row.generation,
        iteration: row.iteration,
        details: {
          timing: JSON.parse(row.timing),
          round: row.round,
          reports,
          required_checks: JSON.parse(row.required_checks),
          verification_executor: row.verification_executor,
          verification_policy: { strategy: row.strategy },
          snapshot: { digest: row.digest },
        },
      };
    });
}

function timing(item) {
  const input = item.details.timing;
  const selected = (data) =>
    Object.fromEntries(
      clocks.filter((key) => Number.isFinite(data?.[key]) && data[key] >= 0).map((key) => [key, data[key]]),
    );
  return {
    phase: phaseNames.includes(item.phase) ? item.phase : "unknown",
    iteration: Number.isSafeInteger(item.iteration) ? item.iteration : 0,
    generation: Number.isSafeInteger(item.generation) ? item.generation : null,
    timing: input
      ? {
          ...selected(input),
          ...(input.accumulated && {
            accumulated: selected(input.accumulated),
          }),
          ...(typeof input.start_observed === "boolean" && {
            start_observed: input.start_observed,
          }),
        }
      : null,
  };
}

function report(db, id, checks) {
  const run = db
    .prepare(
      `
    SELECT r.id, json_extract(r.snapshot_json,'$.status') AS status, json_extract(r.snapshot_json,'$.elapsed_ms') AS elapsed_ms,
      json_extract(r.snapshot_json,'$.generation') AS generation, json_extract(r.snapshot_json,'$.harness_mode') AS mode
    FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id AND s.deleted_at IS NULL
    WHERE r.id=? AND json_extract(r.snapshot_json,'$.id')=r.id
      AND (s.workspace_id IS NULL OR EXISTS(SELECT 1 FROM zeek_workspaces w WHERE w.id=s.workspace_id AND w.deleted_at IS NULL))
    `,
    )
    .get(id);
  if (!run) throw new Error();
  const attempts = readAttempts(db, run.id);
  const models = attempts.filter((a) => a.kind === "model");
  const tools = attempts.filter((a) => a.kind === "tool");
  const lifecycle = db
    .prepare(
      `
    SELECT committed_at AS at, json_extract(payload_json,'$.status') AS status FROM zeek_events
    WHERE run_id=? AND type IN ('run.status','run.finished') ORDER BY sequence`,
    )
    .all(id);
  const commands = db
    .prepare(
      `
    SELECT count(*) AS count, count(*) FILTER (WHERE json_extract(snapshot_json,'$.status')='exited'
      AND json_extract(snapshot_json,'$.exit_code')=0 AND json_extract(snapshot_json,'$.termination_reason')='completed')
      AS passed FROM zeek_processes WHERE run_id=?`,
    )
    .get(id);
  const steer = db
    .prepare(
      `
    SELECT count(*) AS count FROM zeek_run_inputs WHERE run_id=? AND json_extract(snapshot_json,'$.kind')='steer'
  `,
    )
    .get(id);
  const candidates = reviews(db, id);
  const initial = phases(db, id, true).find((item) => formal(item));
  const first = formal(initial, candidates);
  const earlier = scoredReviews(initial, candidates).find((item) => item.round < initial.details.round);
  const current = phases(db, id, false);
  const phase = current.findLast((item) => item.phase === "verify" && item.generation === run.generation);
  const review = formal(phase, candidates);
  return {
    format: "zeek.evaluation/1",
    run_id: id,
    status: runStates.includes(run.status) ? run.status : "unknown",
    harness_mode: ["standard", "sim"].includes(run.mode) ? run.mode : null,
    ...elapsed(run, attempts, lifecycle),
    model_attempts: tally(models, "status", attemptStates),
    tool_attempts: tally(tools, "status", attemptStates),
    tool_argument_rejections: rejections(db, id),
    ...usage(models),
    processes: { ...commands, not_passed: commands.count - commands.passed },
    steer_inputs: steer.count,
    first_formal_verdict: earlier ? { acceptance: earlier.status } : first?.verdict ?? null,
    first_formal_pass: earlier ? earlier.status === "passed" : first?.passed ?? null,
    scored_reviews: scoredReviews(phase, candidates),
    current_formal: review,
    independent_checks: external(checks, run, review),
    phase_timings: current.map(timing),
    notice:
      "One run including child attempts. Token subtotals do not establish billing. " +
      "Rejection counts include only retained argument errors before execution. " +
      "Independent checks are external observations and do not change service verdicts.",
  };
}

export function runMetrics(database, id, independentChecks) {
  if (!id || !/^[A-Za-z0-9._-]{1,128}$/.test(id)) throw new Error();
  const checks = readChecks(independentChecks);
  const db = new DatabaseSync(pathOf(database), {
    readOnly: true,
    allowExtension: false,
  });
  try {
    db.exec("PRAGMA trusted_schema=OFF; PRAGMA query_only=ON; BEGIN");
    return report(db, id, checks);
  } finally {
    db.close();
  }
}

if (import.meta.main) {
  try {
    const { values } = parseArgs({
      options: {
        database: { type: "string" },
        "run-id": { type: "string" },
        "independent-checks": { type: "string" },
      },
    });
    console.log(JSON.stringify(runMetrics(values.database, values["run-id"], values["independent-checks"]), null, 2));
  } catch {
    console.error(
      "Cannot read the selected run or bind observations to its current review. " +
        "Use --database FILE --run-id ID [--independent-checks FILE].",
    );
    process.exitCode = 2;
  }
}
