import { ServiceError } from "../client-sdk/protocol";
import type { RequestOptions } from "../client-sdk/transport";

export function interruptedConnection(error: unknown): error is ServiceError {
  return error instanceof ServiceError && error.code === "connection_failed" && error.detail.retryable;
}

export function snapshotExpired(error: unknown) {
  return (
    error instanceof ServiceError &&
    error.detail.status === 410 &&
    error.code === "snapshot_expired"
  );
}
export function resourceUnavailable(error: unknown) {
  return (
    error instanceof ServiceError &&
    [404, 410].includes(error.detail.status ?? 0)
  );
}
export function firstPage(options: RequestOptions): RequestOptions {
  const {
    cursor: _cursor,
    snapshot_cursor: _snapshot,
    ...query
  } = options.query || {};
  return { ...options, ...(options.query ? { query } : {}) };
}
