// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
const native = vi.hoisted(() => ({
  invoke: vi.fn(async () => {}),
  isTauri: vi.fn(() => true),
}));
vi.mock("@tauri-apps/api/core", () => native);
afterEach(() => {
  vi.resetModules();
  vi.clearAllMocks();
});

it("records stack locations without copying the error message or submitted content", async () => {
  const { reportClientError } = await import("../src/bridge/diagnostics");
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
    await import("../src/bridge/diagnostics");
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
