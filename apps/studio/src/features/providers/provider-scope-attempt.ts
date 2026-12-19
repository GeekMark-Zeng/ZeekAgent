import { record, text, type RecordValue } from "../../../../../packages/client-core/records";

export interface ScopeMigrationAttempt {
  requestId: string;
  headers: Record<string, string>;
  body: RecordValue;
  preview: RecordValue;
  providerName: string;
}
const key = (endpoint: string, id: string) =>
  `zeek-provider-scope:${encodeURIComponent(endpoint)}:${id}`;

export function savedScopeAttempt(
  endpoint: string,
  id: string,
): ScopeMigrationAttempt | null {
  try {
    const value = record(
      JSON.parse(localStorage.getItem(key(endpoint, id)) || "null"),
    );
    if (
      !/^[0-9a-f-]{36}$/i.test(text(value.requestId)) ||
      !/^"[1-9][0-9]*"$/.test(text(record(value.headers)["If-Match"])) ||
      !text(record(value.body).preview_digest) ||
      text(record(value.preview).provider_id) !== id
    )
      return null;
    return value as unknown as ScopeMigrationAttempt;
  } catch {
    return null;
  }
}

export function storeScopeAttempt(
  endpoint: string,
  id: string,
  attempt: ScopeMigrationAttempt | null,
) {
  try {
    if (attempt)
      localStorage.setItem(key(endpoint, id), JSON.stringify(attempt));
    else localStorage.removeItem(key(endpoint, id));
  } catch {
    // The server journal still recovers accepted work when local storage is unavailable.
  }
}
