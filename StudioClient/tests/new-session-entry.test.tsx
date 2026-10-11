// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
vi.mock("../src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Conversation</div>,
}));
beforeEach(() => vi.stubGlobal("innerWidth", 1440));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it("opens a blank conversation instead of the session configuration dialog", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "New session" }));
  expect(context.openAction).not.toHaveBeenCalled();
  expect(context.selectSession).toHaveBeenCalledWith("");
  expect(context.navigate).toHaveBeenCalledWith("sessions");
});

it("does not replace a blank draft with the first session after a list refresh", () => {
  const context = clientContext({ connected: false, selectedSessionId: "" });
  context.api.set(
    "listSessions",
    { query: {} },
    { items: [{ id: "existing", title: "Existing" }] },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(screen.getByRole("button", { name: "Existing" })).toBeTruthy();
  expect(context.selectSession).not.toHaveBeenCalled();
});

it("keeps the footer on the main Agent context after a child captures input", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set(
    "getSessionContext",
    { path: { session_id: "s1" } },
    {
      invocation_id: "child",
      estimated_input_tokens: 10764,
    },
  );
  context.api.set(
    "getInvocation",
    { path: { invocation_id: "child" } },
    {
      id: "child",
      parent_id: "main",
      run_id: "run",
      kind: "subagent",
    },
  );
  context.api.set(
    "getInvocation",
    { path: { invocation_id: "main" } },
    {
      id: "main",
      parent_id: null,
      run_id: "run",
      kind: "main_agent",
    },
  );
  context.api.set(
    "getInvocationContext",
    { path: { invocation_id: "main" } },
    {
      invocation_id: "main",
      estimated_input_tokens: 55555,
    },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const counter = await screen.findByRole("button", {
    name: "Main Agent context: 55555 tokens",
  });
  expect(screen.queryByText(/10764/)).toBeNull();
  fireEvent.click(counter);
  expect(context.openAction).toHaveBeenCalledWith({
    operation: "getInvocationContext",
    options: { path: { invocation_id: "main" } },
  });
});
