import type { DiagnosticLog } from "./diagnostics";

export async function reportStartupFailure(error: unknown, diagnostic: DiagnosticLog,
  showError: () => void, quit: () => void) {
  diagnostic.record("desktop_start_failed", {
    category: error instanceof Error ? error.name : "UnknownError",
    reason: error instanceof Error ? error.message : "Unknown startup failure",
  });
  // The native error dialog blocks the event loop, and exit can discard queued writes.
  await diagnostic.flush();
  showError();
  quit();
}
