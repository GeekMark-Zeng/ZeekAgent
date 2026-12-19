import { record, type RecordValue } from "../../../packages/client-core/records";

export function retryNotice(message: RecordValue, block: RecordValue) {
  const data = record(block.data);
  return message.role === "system" &&
    block.type === "text" &&
    data.kind === "model_retry" &&
    typeof data.request_id === "string" &&
    Number.isInteger(data.retry_attempt) &&
    Number(data.retry_attempt) > 0 &&
    Number.isInteger(data.max_retries) &&
    Number(data.max_retries) >= Number(data.retry_attempt)
    ? data
    : undefined;
}

export function retryLabel(
  data: RecordValue,
  translate: (value: string) => string,
  active = false,
) {
  const label = active
    ? data.reason === "timeout"
      ? "Service request timed out, retrying ({current}/{max})"
      : data.reason === "connection"
        ? "Network connection failed, retrying ({current}/{max})"
        : data.reason === "service_unavailable"
          ? "Service temporarily unavailable, retrying ({current}/{max})"
          : data.reason === "rate_limited"
            ? "Service rate limit reached, retrying ({current}/{max})"
            : "Service request failed, retrying ({current}/{max})"
    : data.reason === "timeout"
      ? "Service request timed out, retry scheduled ({current}/{max})"
      : data.reason === "connection"
        ? "Network connection failed, retry scheduled ({current}/{max})"
        : data.reason === "service_unavailable"
          ? "Service temporarily unavailable, retry scheduled ({current}/{max})"
          : data.reason === "rate_limited"
            ? "Service rate limit reached, retry scheduled ({current}/{max})"
            : "Service request failed, retry scheduled ({current}/{max})";
  return translate(label)
    .replace("{current}", String(data.retry_attempt))
    .replace("{max}", String(data.max_retries));
}
