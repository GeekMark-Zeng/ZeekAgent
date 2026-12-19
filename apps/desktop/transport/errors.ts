import { ServiceError, type ErrorDetail } from "../../../packages/client-sdk/protocol";

export function failure(
  code: string,
  message: string,
  extra: Partial<ErrorDetail> = {},
) {
  return new ServiceError({ code, message, retryable: false, ...extra });
}
export function cancelled() {
  return failure(
    "client_cancelled",
    "Client request cancelled. Service execution is unchanged.",
  );
}
export function errorDetail(error: unknown): ErrorDetail {
  if (error instanceof ServiceError) return error.detail;
  return {
    code: "desktop_error",
    message: "The desktop operation failed. Check the client diagnostic log.",
    retryable: false,
  };
}
export function networkError(error: unknown, aborted = false): ServiceError {
  if (aborted) return cancelled();
  if (error instanceof ServiceError) return error;
  const cause = error as NodeJS.ErrnoException | null;
  const code = cause?.code;
  if (
    (code === "EACCES" || code === "EPERM") &&
    (cause?.syscall === "connect" || cause?.syscall === "getaddrinfo")
  )
    return failure(
      "connection_failed",
      "The operating system denied the service connection. Check the application's network permissions.",
      { details: { reason: code, connect: true } },
    );
  if (
    [
      "ENOENT",
      "EACCES",
      "EPERM",
      "ENOSPC",
      "EBUSY",
      "EISDIR",
      "ENOTDIR",
      "EEXIST",
    ].includes(code || "")
  )
    return failure(
      "file_error",
      code === "ENOSPC"
        ? "There is not enough disk space to complete the file operation."
        : "The selected file could not be accessed or replaced. Check its location, permissions and whether it is open in another application.",
      { details: { reason: code } },
    );
  const timeout = code === "ETIMEDOUT";
  return failure(
    "connection_failed",
    timeout
      ? "The service request timed out."
      : "Connection to the background service was interrupted. Reconnecting may restore updates.",
    {
      retryable: true,
      details: {
        timeout,
        connect: ["ECONNREFUSED", "ENOTFOUND"].includes(code || ""),
      },
    },
  );
}
