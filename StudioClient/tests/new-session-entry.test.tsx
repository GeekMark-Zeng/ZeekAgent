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
