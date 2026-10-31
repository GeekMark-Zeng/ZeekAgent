import { record, text, type RecordValue } from "./records";

export function reasoningTiming(value: unknown): RecordValue | null {
  const timing = record(value);
  const first = text(timing.first_observed_at);
  const last = text(timing.last_observed_at);
  const count = timing.fragment_count;
  if (
    timing.format !== "zeek.reasoning-timing/1" ||
    typeof count !== "number" ||
    !Number.isSafeInteger(count) ||
    count < 1 ||
    !first ||
    first.length > 64 ||
    !last ||
    last.length > 64 ||
    !Number.isFinite(Date.parse(first)) ||
    !Number.isFinite(Date.parse(last)) ||
    Date.parse(last) < Date.parse(first)
  )
    return null;
  return {
    format: timing.format,
    first_observed_at: first,
    last_observed_at: last,
    fragment_count: count,
  };
}

export function reasoningDisplayData(value: unknown): RecordValue | null {
  const timing = reasoningTiming(record(value).reasoning_timing);
  return timing ? { reasoning_timing: timing } : null;
}

export function reasoningDurationMs(block: RecordValue): number | null {
  const timing = reasoningTiming(record(block.data).reasoning_timing);
  if (!timing || Number(timing.fragment_count) < 2) return null;
  return (
    Date.parse(text(timing.last_observed_at)) -
    Date.parse(text(timing.first_observed_at))
  );
}
