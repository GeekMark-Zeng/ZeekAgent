// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ContextPanel } from "../../apps/studio/src/features/conversation/ContextPanel";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
afterEach(() => {
  cleanup();
  localStorage.clear();
});
function show(data: unknown) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "getSessionContextWindow",
    { path: { session_id: "s1" } },
    data,
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ContextPanel
          sessionId="s1"
          invocations={[{ id: "main", kind: "main_agent" }]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}
it("shows actual compression capacity rather than the full model window as usable input", () => {
  show({
    status: "ready",
    estimated_input_tokens: 1000,
    compression_threshold_tokens: 120000,
    context_window_tokens: 128000,
    output_reserve_tokens: 8000,
    remaining_tokens: 119000,
    automatic_compression: true,
  });
  expect(screen.getByText(/128,000/)).toBeTruthy();
  expect(screen.getByText("8,000 tokens")).toBeTruthy();
  expect(screen.getByText("120,000 tokens")).toBeTruthy();
  expect(screen.getByText("119,000 tokens")).toBeTruthy();
  expect(screen.queryByText("Requested reasoning effort")).toBeNull();
});
it("does not invent capacity before a model is resolved", () => {
  show({ status: "unavailable" });
  expect(
    screen.getByText("The session window is not available yet."),
  ).toBeTruthy();
  expect(screen.queryByRole("meter")).toBeNull();
});
