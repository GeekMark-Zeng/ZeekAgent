// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
const native = vi.hoisted(() => ({
  invoke: vi.fn(async (..._args: unknown[]) => {}),
  available: vi.fn(() => true),
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  desktopAvailable: native.available,
  desktopBridge: () => ({
    diagnostic: (report: unknown) =>
      native.invoke("record_client_diagnostic", report),
  }),
}));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetModules();
  vi.clearAllMocks();
});

it("records numeric heap samples and stops sampling after disposal", async () => {
  vi.useFakeTimers();
  vi.stubGlobal("performance", {
    now: () => 0,
    memory: {
      usedJSHeapSize: 100,
      totalJSHeapSize: 200,
      jsHeapSizeLimit: 1000,
      privateContent: "private",
    },
  });
  const { installClientDiagnostics } =
    await import("../../packages/desktop-bridge/diagnostics");
  const stop = installClientDiagnostics();
  vi.advanceTimersByTime(30000);
  expect(native.invoke).toHaveBeenCalledExactlyOnceWith(
    "record_client_diagnostic",
    {
      source: "window",
      category: "HeapUsage",
      stack: JSON.stringify({
        used_heap_bytes: 100,
        allocated_heap_bytes: 200,
        heap_limit_bytes: 1000,
      }),
    },
  );
  stop();
  vi.advanceTimersByTime(60000);
  expect(native.invoke).toHaveBeenCalledTimes(1);
});

it("records stack locations without copying the error message or submitted content", async () => {
  const { reportClientError } = await import("../../packages/desktop-bridge/diagnostics");
  const error = new TypeError("private prompt and password");
  error.stack =
    "TypeError: private prompt and password\n    at render (http://localhost:1420/src/App.tsx:20:3)";
  reportClientError("react", error, "\n    at App");
  const [, report] = native.invoke.mock.calls[0] as unknown as [
    string,
    { stack: string; category: string },
  ];
  expect(report.category).toBe("TypeError");
  expect(report.stack).toContain("App.tsx:20:3");
  expect(JSON.stringify(report)).not.toContain("private prompt");
});

it("limits repeated unhandled errors and removes listeners during hot reload", async () => {
  const { installClientDiagnostics } =
    await import("../../packages/desktop-bridge/diagnostics");
  const stop = installClientDiagnostics();
  const observe = () => {};
  window.addEventListener("error", observe);
  for (let i = 0; i < 25; i++)
    window.dispatchEvent(
      new ErrorEvent("error", { error: new Error("failure") }),
    );
  expect(native.invoke).toHaveBeenCalledTimes(20);
  stop();
  window.dispatchEvent(new ErrorEvent("error", { error: new Error("later") }));
  expect(native.invoke).toHaveBeenCalledTimes(20);
  window.removeEventListener("error", observe);
});
