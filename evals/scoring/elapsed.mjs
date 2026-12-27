// An estimate from observed intervals, never a proxy for provider billing.
function millis(value) {
  return Number.isFinite(value) && value >= 0 ? value : null;
}

function timestamp(value) {
  if (typeof value !== "string" || !/(Z|[+-]\d\d:\d\d)$/.test(value)) return NaN;
  const fraction = value.match(/\.\d{3}(\d+)/)?.[1];
  return Date.parse(value) + (fraction ? Number("0." + fraction) : 0);
}

function windows(events) {
  const active = [];
  let start = null;
  let last = -Infinity;
  for (const event of events) {
    const at = timestamp(event.at);
    if (!Number.isFinite(at) || at < last || typeof event.status !== "string") return [];
    last = at;
    if (event.status === "running") start ??= at;
    else if (start !== null) {
      active.push([start, at]);
      start = null;
    }
  }
  return start === null ? active : [];
}

// Intersect only active intervals. Pauses were removed once by the service.
function add(items, start, end, active) {
  if (end <= start) return;
  let lo = 0;
  let hi = active.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (active[mid][1] <= start) lo = mid + 1;
    else hi = mid;
  }
  for (let i = lo; i < active.length && active[i][0] < end; ++i) {
    items.push([Math.max(active[i][0], start), Math.min(active[i][1], end)]);
  }
}

function union(items) {
  let total = 0;
  let right = -Infinity;
  for (const [start, end] of items.sort((a, b) => a[0] - b[0])) {
    total += Math.max(0, end - Math.max(start, right));
    right = Math.max(right, end);
  }
  return total;
}

export function elapsed(run, attempts, events) {
  const active = windows(events);
  const models = [];
  const work = [];
  const waits = [];
  let invalid = false;
  let unknown = 0;
  let unidentified = 0;
  let timeouts = 0;
  for (const attempt of attempts) {
    const start = timestamp(attempt.created_at);
    const end = timestamp(attempt.updated_at);
    if (!(start <= end) || attempt.status === "running") {
      invalid = true;
      if (attempt.kind === "model") ++unknown;
      continue;
    }
    if (attempt.kind === "tool") {
      // A join can span an entire child model call and is not independent work.
      if (attempt.tool_name !== "wait_agent_tasks") add(work, start, end, active);
      if (!attempt.tool_name) ++unidentified;
      continue;
    }
    models.push([start, end]);
    const duration = millis(attempt.output_performance?.duration_ms);
    const first = millis(attempt.output_performance?.first_output_ms);
    const timeout =
      attempt.status === "failed" &&
      attempt.error_code === "model_timeout" &&
      attempt.output_performance?.observed_output_tokens === 0 &&
      first === null;
    if (duration === null || (!timeout && (first === null || first > duration))) {
      ++unknown;
      add(work, start, end, active);
      continue;
    }
    if (timeout) ++timeouts;
    // Some provider clocks include local preparation before the attempt started.
    const leading = Math.max(0, duration - (end - start));
    const boundary = Math.min(end, start + Math.max(0, (timeout ? duration : first) - leading));
    add(waits, start, boundary, active);
    add(work, boundary, end, active);
  }
  const observed = union(waits);
  const deduction = Math.max(0, union([...waits, ...work]) - union(work));
  const elapsed = millis(run.elapsed_ms);
  const available =
    Boolean(active.length) &&
    !invalid &&
    ["succeeded", "failed", "cancelled"].includes(run.status) &&
    elapsed !== null &&
    Math.round(deduction) <= Math.round(elapsed);
  return {
    model_interval_union_ms: Math.round(union(models)),
    active_elapsed_ms: elapsed,
    time_excluding_model_wait: {
      method: "observed_first_output_interval_union",
      estimated: true,
      active_elapsed_ms: elapsed,
      observed_wait_union_ms: active.length ? Math.round(observed) : null,
      parallel_work_during_wait_ms: active.length ? Math.round(Math.max(0, observed - deduction)) : null,
      deducted_wait_ms: available ? Math.round(deduction) : null,
      net_elapsed_ms: available ? Math.round(elapsed - deduction) : null,
      unmeasured_model_attempts: unknown,
      unidentified_tool_attempts: unidentified,
      timeout_wait_attempts: timeouts,
      coverage_complete: available && unknown === 0 && unidentified === 0,
      notice:
        "Only observed pre-output waits, including no-output timeouts, are removed. " +
        "Concurrent work and unknown intervals remain. Incomplete coverage gives an upper estimate.",
    },
  };
}
