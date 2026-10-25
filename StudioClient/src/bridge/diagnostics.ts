import { desktopBridge, desktopAvailable } from "./channel-client";

let windowStart = 0;
let reports = 0;
export function reportClientError(
  source: "window" | "promise" | "react",
  error: unknown,
  componentStack = "",
) {
  if (!desktopAvailable()) return;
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
  void desktopBridge()?.diagnostic({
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
  const memoryTimer = setInterval(() => {
    if (!desktopAvailable()) return;
    const memory = (
      performance as Performance & {
        memory?: {
          usedJSHeapSize: number;
          totalJSHeapSize: number;
          jsHeapSizeLimit: number;
        };
      }
    ).memory;
    if (!memory) return;
    const values = [
      memory.usedJSHeapSize,
      memory.totalJSHeapSize,
      memory.jsHeapSizeLimit,
    ];
    if (!values.every((value) => Number.isSafeInteger(value) && value >= 0))
      return;
    void desktopBridge()?.diagnostic({
      source: "window",
      category: "HeapUsage",
      stack: JSON.stringify({
        used_heap_bytes: values[0],
        allocated_heap_bytes: values[1],
        heap_limit_bytes: values[2],
      }),
    }).catch(() => {});
  }, 30000);
  return () => {
    clearInterval(memoryTimer);
    window.removeEventListener("error", onError);
    window.removeEventListener("unhandledrejection", onRejection);
  };
}
