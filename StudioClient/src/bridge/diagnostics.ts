import { invoke, isTauri } from "@tauri-apps/api/core";

let windowStart = 0;
let reports = 0;
export function reportClientError(
  source: "window" | "promise" | "react",
  error: unknown,
  componentStack = "",
) {
  if (!isTauri()) return;
  const now = Date.now();
  if (now - windowStart > 60000) {
    windowStart = now;
    reports = 0;
  }
  if (++reports > 20) return;
  // Error messages can contain model output or secrets. Capture frame locations only.
  const category =
    error instanceof Error
      ? error.name.replace(/[^a-z0-9]/gi, "").slice(0, 64)
      : "UnknownError";
  const frames =
    error instanceof Error
      ? (error.stack || "")
          .split("\n")
          .slice(1)
          .filter((line) => /^\s*at\s/.test(line))
          .join("\n")
      : "";
  void invoke("record_client_diagnostic", {
    source,
    category,
    stack: `${frames}\n${componentStack}`.slice(0, 8192),
  }).catch(() => {});
}

export function installClientDiagnostics() {
  const onError = (event: ErrorEvent) =>
    reportClientError("window", event.error);
  const onRejection = (event: PromiseRejectionEvent) =>
    reportClientError("promise", event.reason);
  window.addEventListener("error", onError);
  window.addEventListener("unhandledrejection", onRejection);
  return () => {
    window.removeEventListener("error", onError);
    window.removeEventListener("unhandledrejection", onRejection);
  };
}
