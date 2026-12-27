const counts = [
  "input_tokens",
  "output_tokens",
  "total_tokens",
  "cache_read_tokens",
  "cache_creation_tokens",
  "reasoning_tokens",
];
const estimates = [
  "system_tokens",
  "conversation_tokens",
  "tool_result_tokens",
  "tool_tokens",
  "response_format_tokens",
];
const activities = [
  "intent",
  "summary",
  "job",
  "probe",
  "report_correction",
  "verification",
  "implementation",
  "repair",
  "delivery",
  "agent",
];

// A partial sum is useful as a lower bound but cannot stand in for a total.
function sum(rows, fields, prop) {
  return Object.fromEntries(
    fields.map((name) => {
      const values = rows.map((row) => row[prop]?.[name]).filter((n) => Number.isSafeInteger(n) && n >= 0);
      const known_sum = values.reduce((a, b) => a + b, 0);
      if (!Number.isSafeInteger(known_sum)) throw new RangeError("Invalid counter.");
      return [
        name,
        {
          known_sum,
          unknown_attempts: rows.length - values.length,
          complete: values.length === rows.length,
        },
      ];
    }),
  );
}

function totals(observations, length) {
  return Object.fromEntries(
    Object.entries(observations).map(([name, item]) => [name, length && item.complete ? item.known_sum : null]),
  );
}

function group(rows, observations) {
  const summary = { requests: rows.length };
  for (const [name, item] of Object.entries(observations)) {
    const reported_requests = rows.length - item.unknown_attempts;
    if (reported_requests && !item.complete) {
      summary.partial_usage ??= {};
      summary.partial_usage[name] = {
        known_sum: item.known_sum,
        reported_requests,
      };
    }
  }
  return summary;
}

function groups(models, by) {
  return Object.fromEntries(
    Object.entries(Object.groupBy(models, by)).map(([name, rows]) => {
      const data = sum(rows, counts, "usage");
      return [name, { ...group(rows, data), ...totals(data, rows.length) }];
    }),
  );
}

export function usage(models) {
  const tokens = sum(models, counts, "usage");
  const eligible = models.every((row) => row.usage?.source === "provider" && row.usage?.estimated === false);
  const input = tokens.input_tokens.known_sum;
  const cached = tokens.cache_read_tokens.known_sum;
  const ratio =
    eligible && tokens.input_tokens.complete && tokens.cache_read_tokens.complete && input > 0 && cached <= input
      ? cached / input
      : null;
  return {
    tokens,
    cache_read_fraction: ratio,
    requests: {
      ...group(models, tokens),
      actor: groups(models, (row) => (row.child ? "child" : "main")),
      activity: groups(models, ({ estimate }) =>
        activities.includes(estimate.activity) ? estimate.activity : "unknown",
      ),
      input_estimates: totals(sum(models, estimates, "estimate"), models.length),
    },
  };
}
