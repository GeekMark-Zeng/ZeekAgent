// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ViewErrorBoundary } from "../../apps/studio/src/ViewErrorBoundary";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
it("keeps navigation available and lets a failed view recover", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.spyOn(console, "error").mockImplementation(() => {});
  let failed = true;
  function View() {
    if (failed) throw new Error("The view failed to render");
    return <p>Recovered view</p>;
  }
  render(
    <PreferencesProvider>
      <button>Navigation</button>
      <ViewErrorBoundary resetKey="settings">
        <View />
      </ViewErrorBoundary>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("button", { name: "Navigation" })).toBeTruthy();
  expect(screen.getByRole("alert").textContent).toContain(
    "The view failed to render",
  );
  failed = false;
  fireEvent.click(screen.getByRole("button", { name: "Reopen view" }));
  expect(screen.getByText("Recovered view")).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
});
it("clears a view error when navigation changes without resetting healthy children", () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  function Broken(): never {
    throw new Error("Broken settings");
  }
  const { rerender } = render(
    <ViewErrorBoundary resetKey="settings">
      <Broken />
    </ViewErrorBoundary>,
  );
  expect(screen.getByRole("alert")).toBeTruthy();
  rerender(
    <ViewErrorBoundary resetKey="sessions">
      <input aria-label="Draft" defaultValue="Saved text" />
    </ViewErrorBoundary>,
  );
  const input = screen.getByRole("textbox", { name: "Draft" });
  rerender(
    <ViewErrorBoundary resetKey="session-promoted">
      <input aria-label="Draft" defaultValue="Saved text" />
    </ViewErrorBoundary>,
  );
  expect(screen.getByRole("textbox", { name: "Draft" })).toBe(input);
});
