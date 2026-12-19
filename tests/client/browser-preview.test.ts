import { describe, expect, it } from "vitest";
import {
  validateBrowserDisplay,
  validateBrowserControl,
} from "../../contracts/ipc/browser";

describe("browser preview boundary", () => {
  it("rejects invalid geometry and arbitrary target identifiers", () => {
    expect(() =>
      validateBrowserDisplay({ sessionId: "s", executionId: "main-window" }),
    ).toThrow();
    expect(() =>
      validateBrowserDisplay({
        sessionId: "s",
        executionId: "a".repeat(48),
        rectangle: { x: -1, y: 0, width: 10, height: 10 },
      }),
    ).toThrow();
    expect(() =>
      validateBrowserDisplay({
        sessionId: "s",
        executionId: "a".repeat(48),
        rectangle: { x: 0, y: 0, width: Infinity, height: 10 },
      }),
    ).toThrow();
  });
  it("accepts scoped visibility changes without an arbitrary URL or script", () => {
    expect(
      validateBrowserDisplay({ sessionId: "s", executionId: null }),
    ).toEqual({ sessionId: "s", executionId: null });
    expect(() =>
      validateBrowserDisplay({
        sessionId: "s",
        executionId: null,
        url: "file:///private",
      }),
    ).toThrow();
  });
  it("admits only an owned execution identity for manual inspection", () => {
    const input = { sessionId: "session", executionId: "a".repeat(48) };
    expect(validateBrowserControl(input)).toEqual(input);
    expect(() =>
      validateBrowserControl({ ...input, script: "process.exit()" }),
    ).toThrow();
    expect(() =>
      validateBrowserControl({ ...input, executionId: null }),
    ).toThrow();
  });
  it("allows a hidden surface to target only its own execution", () => {
    const input = { sessionId: "session", executionId: "a".repeat(48) };
    expect(validateBrowserDisplay(input)).toEqual(input);
    expect(() =>
      validateBrowserDisplay({ ...input, executionId: "unscoped" }),
    ).toThrow();
  });
});
