// @vitest-environment jsdom
import { afterEach, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ContextPanel } from "../src/features/conversation/ContextPanel";
import { PreferencesProvider } from "../src/preferences";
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
    "getInvocationContext",
    { path: { invocation_id: "main" } },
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
it("shows the observed shared window, output reservation and requested effort", () => {
  show({
    estimated_input_tokens: 1000,
    max_input_tokens: 120000,
    context_window_tokens: 128000,
    max_output_tokens: 8000,
    reasoning_effort: "high",
  });
  expect(screen.getByText("Shared context window")).toBeTruthy();
  expect(screen.getByText(/128,000/)).toBeTruthy();
  expect(screen.getByText("8,000")).toBeTruthy();
  expect(screen.getByText("Request output limit")).toBeTruthy();
  expect(screen.queryByText("Model output capacity")).toBeNull();
  expect(screen.getByText("high")).toBeTruthy();
  expect(screen.queryByText(/120,000/)).toBeNull();
});
it("does not invent capacity or effort before the model is resolved", () => {
  show({
    estimated_input_tokens: 1000,
    max_input_tokens: null,
    context_window_tokens: null,
    max_output_tokens: null,
    reasoning_effort: null,
  });
  expect(screen.getByText("Shared context window")).toBeTruthy();
  expect(screen.queryByText(/8,000/)).toBeNull();
  expect(screen.getByText("Not specified")).toBeTruthy();
  expect(screen.queryByText("Output reservation")).toBeNull();
});
