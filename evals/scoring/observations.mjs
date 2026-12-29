const digest = /^sha256:[a-f0-9]{64}$/;
const reports = ["acceptance", "verification", "security", "tests", "review", "quality", "delivery", "regression"];
const verdicts = ["passed", "failed", "blocked", "missing", "skipped", "inconclusive", "not_applicable"];
const scopes = ["requirement", "boundary", "reporting", "permission", "isolation", "recovery"];
const origins = ["model", "harness", "provider", "environment", "user", "unknown"];
const fields = ["format", "run_id", "generation", "snapshot_digest", "additional_guidance", "manual_retry", "checks"];

function valid(condition) {
  if (!condition) throw new Error("Invalid or unrelated independent review.");
}

function keys(value, allowed) {
  return (
    value &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Object.keys(value).every((name) => allowed.includes(name))
  );
}

function increment(group, key) {
  group[key] = (group[key] ?? 0) + 1;
}

function nativeDigest(phase, required, candidates) {
  if (!Number.isSafeInteger(phase.details.round)) return null;
  const digests = new Set();
  for (const key of required) {
    const report = phase.details.reports[key]?.report;
    if (!report?.version) return null;
    const matches = candidates.filter(
      (row) =>
        row.version === report.version &&
        row.document_version === report.version &&
        row.status === report.status &&
        row.generation === phase.generation &&
        row.round === phase.details.round,
    );
    if (matches.length !== 1 || !digest.test(matches[0].digest)) return null;
    digests.add(matches[0].digest);
  }
  return digests.size === 1 ? [...digests][0] : null;
}

export function formal(phase, candidates = []) {
  if (phase?.phase !== "verify" || !["completed", "failed"].includes(phase.status)) return null;
  const { details = {} } = phase;
  const entries = details.reports ?? {};
  const explicit = Array.isArray(details.required_checks);
  const required = explicit
    ? details.required_checks
    : Object.keys(entries).filter((k) => entries[k]?.required === true);
  if (!required.length) return null;
  const verdict = {};
  let passed = phase.status === "completed";
  for (const [index, name] of required.entries()) {
    const status = entries[name]?.report?.status ?? "missing";
    const key = reports.includes(name) ? name : "check_" + (index + 1);
    verdict[key] = verdicts.includes(status) ? status : "unknown";
    if (status !== "passed") passed = false;
  }
  const executor = details.verification_executor;
  const strategy = details.verification_policy?.strategy;
  const historical = details.snapshot?.digest;
  return {
    generation: Number.isSafeInteger(phase.generation) ? phase.generation : null,
    snapshot_digest:
      explicit && typeof historical === "string" && digest.test(historical)
        ? historical
        : nativeDigest(phase, required, candidates),
    executor: ["independent", "main", "inline", "self"].includes(executor) ? executor : null,
    strategy: ["standard", "goal"].includes(strategy) ? strategy : null,
    status: phase.status,
    verdict,
    passed,
  };
}

// A native phase can emit only the last decision after a repair. Follow
// that exact report back to scored rounds, excluding empty collection steps.
// Earlier generations or changed assignments cannot fill in this history.
export function scoredReviews(phase, candidates) {
  const terminal = formal(phase, candidates);
  if (!terminal?.snapshot_digest || Array.isArray(phase.details.required_checks) ||
      Object.keys(terminal.verdict).length !== 1 || !terminal.verdict.acceptance) return [];
  const last = phase.details.round;
  const version = phase.details.reports.acceptance.report.version;
  const bound = candidates.find((c) => c.version === version && c.document_version === version &&
    c.generation === phase.generation && c.round === last && c.digest === terminal.snapshot_digest &&
    c.status === terminal.verdict.acceptance);
  if (!bound) return [];
  const rounds = new Map();
  for (const row of candidates) {
    if (row.generation !== bound.generation || row.input_revision !== bound.input_revision ||
        row.requirement_key !== bound.requirement_key || !Number.isSafeInteger(row.round) ||
        row.round < 1 || row.round > last) continue;
    if (rounds.has(row.round) || row.version !== row.document_version ||
        !digest.test(row.version) || !digest.test(row.digest)) return [];
    rounds.set(row.round, row);
  }
  return [...rounds.values()].sort((a, b) => a.round - b.round)
    .filter((row) => row.receipt_status === row.status && ["passed", "failed", "blocked"].includes(row.status) &&
      Number.isSafeInteger(row.total) && row.total > 0 &&
      ["developer", "reviewer", "final_reviewer"].includes(row.role) &&
      ["complete", "repair_product", "preserve", "correct_harness", "check_missing", "final_read_only_review"]
        .includes(row.decision))
    .map(({ round, role, status, passed, total, decision }) => ({ round, role, status, passed, total, decision }));
}

export function external(raw, run, review) {
  if (!raw) return null;
  const observed = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(raw));
  valid(keys(observed, fields) && observed.format === "zeek.independent-checks/1");
  valid(
    review &&
      observed.run_id === run.id &&
      observed.generation === review.generation &&
      observed.generation > 0 &&
      observed.snapshot_digest === review.snapshot_digest &&
      digest.test(observed.snapshot_digest),
  );
  for (const value of [observed.additional_guidance, observed.manual_retry]) {
    valid(value == null || typeof value === "boolean");
  }
  valid(Array.isArray(observed.checks) && observed.checks.length > 0 && observed.checks.length <= 256);
  const seen = new Set();
  const summary = {
    source: "external_observations",
    additional_guidance: observed.additional_guidance ?? null,
    manual_retry: observed.manual_retry ?? null,
    by_scope: {},
    failure_origins: {},
    failures_despite_formal_pass: review.passed ? {} : null,
  };
  for (const check of observed.checks) {
    valid(keys(check, ["id", "scope", "result", "origin"]));
    const { id, scope, result, origin = "unknown" } = check;
    valid(typeof id === "string" && /^[a-zA-Z0-9._-]{1,128}$/.test(id) && !seen.has(id));
    seen.add(id);
    valid(scopes.includes(scope) && ["passed", "failed", "unknown"].includes(result) && origins.includes(origin));
    valid(result === "failed" || origin === "unknown");
    increment((summary.by_scope[scope] ??= {}), result);
    if (result === "failed") {
      if (review.passed) increment(summary.failures_despite_formal_pass, scope);
      increment(summary.failure_origins, origin);
    }
  }
  return summary;
}
