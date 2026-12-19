// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ContextPanel } from "../../apps/studio/src/features/conversation/ContextPanel";
import { ContextStatus } from "../../apps/studio/src/features/conversation/ContextStatus";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("shows an empty session state without a perpetual loading indicator", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext({ connected: true, selectedSessionId: "" });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextPanel sessionId="" />
        <ContextStatus />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByText("Start a session to view its context window."),
  ).toBeTruthy();
  expect(screen.queryByText("Estimated")).toBeNull();
  expect(document.querySelector(".context-panel .actions")).toBeNull();
  const button = screen.getByRole("button", {
    name: /Session context window/,
  });
  expect(button.getAttribute("aria-label")).not.toContain("\uFFFD");
});

function setup(automatic = true) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext({ connected: false, selectedSessionId: "s1" });
  client.api.set(
    "getSessionContextWindow",
    { path: { session_id: "s1" } },
    {
      session_id: "s1",
      context_epoch: 0,
      context_version: 8,
      status: "ready",
      model_ref: "main-model",
      estimated_input_tokens: 70000,
      context_window_tokens: 1048576,
      output_reserve_tokens: 393216,
      input_capacity_tokens: 655360,
      compression_threshold_tokens: 649260,
      remaining_tokens: 583260,
      error_margin_tokens: 2100,
      expected_growth_tokens: 4000,
      automatic_compression: automatic,
      conversation_tokens: 54000,
      system_tokens: 6000,
      tool_tokens: 10000,
    },
  );
  client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "main" } },
    {
      kind: "observed",
      estimated_input_tokens: 3395,
      model_ref: "delivery-model",
      context_window_tokens: 1048576,
      max_output_tokens: 393216,
    },
  );
  client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "child" } },
    {
      kind: "observed",
      estimated_input_tokens: 9000,
      model_ref: "child-model",
    },
  );
  return client;
}

it("shows retained conversation occupancy and compression headroom after a small final reply", () => {
  const client = setup();
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextPanel
          sessionId="s1"
          invocations={[{ id: "main", kind: "main_agent" }]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("heading", { name: "Session context window" }),
  ).toBeTruthy();
  expect(screen.getByText("70,000")).toBeTruthy();
  expect(screen.getByText(/583,260/)).toBeTruthy();
  expect(screen.getByText("Estimated compaction point")).toBeTruthy();
  expect(screen.getByText(/649,260/)).toBeTruthy();
  expect(screen.getByText(/655,360/)).toBeTruthy();
  expect(screen.queryByText("3,395")).toBeNull();
  expect(screen.queryByText("Provider usage")).toBeNull();
});

it("keeps the session window in the footer when reading a child Agent output", () => {
  const client = setup();
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextStatus
          view={{
            endpoint: client.endpoint,
            sessionId: "s1",
            invocationId: "child",
            runId: "run",
            runStatus: "succeeded",
            invocationStatus: "succeeded",
            agentName: "Check",
            isMain: false,
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByRole("button", { name: /Session context window/ }).textContent,
  ).toContain("70.00K");
  expect(screen.queryByText("9.00K tokens")).toBeNull();
});

it("does not promise automatic compression when the policy is disabled", () => {
  const client = setup(false);
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextPanel
          sessionId="s1"
          invocations={[{ id: "main", kind: "main_agent" }]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByText("Automatic compression is disabled.")).toBeTruthy();
  expect(screen.getByText(/583,260/)).toBeTruthy();
  expect(screen.queryByText("Estimated compaction point")).toBeNull();
});
