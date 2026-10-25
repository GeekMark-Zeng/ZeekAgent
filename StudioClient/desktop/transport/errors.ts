import { ServiceError, type ErrorDetail } from "../../src/bridge/protocol";

export function failure(code: string, message: string, extra: Partial<ErrorDetail> = {}) {
  return new ServiceError({ code, message, retryable: false, ...extra });
}
export function cancelled() {
  return failure("client_cancelled", "Client request cancelled. Service execution is unchanged.");
}
export function errorDetail(error: unknown): ErrorDetail {
  if (error instanceof ServiceError) return error.detail;
  return { code: "desktop_error", message: "The desktop operation failed. Check the client diagnostic log.", retryable: false };
}
export function networkError(error: unknown, aborted = false): ServiceError {
  if (aborted) return cancelled();
  if (error instanceof ServiceError) return error;
  const code = (error as NodeJS.ErrnoException)?.code;
  const timeout = code === "ETIMEDOUT";
  return failure("connection_failed", timeout
    ? "The service request timed out."
    : "Connection to the background service was interrupted. Reconnecting may restore updates.",
  { retryable: true, details: { timeout, connect: ["ECONNREFUSED", "ENOTFOUND"].includes(code || "") } });
}
