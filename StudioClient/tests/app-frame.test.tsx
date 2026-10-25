// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../src/App";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Conversation</div>,
}));

beforeEach(() => {
  vi.stubGlobal("innerWidth", 1440);
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function show() {
  const context = clientContext({ connected: false, selectedSessionId: "" });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("keeps home and sidebar actions in the global header while navigation remains available", () => {
  const context = show();
  const header = within(screen.getByRole("banner"));
  const home = header.getByRole("button", { name: "ZeekAgent home" });
  const toggle = header.getByRole("button", {
    name: "Toggle session explorer",
  });
  fireEvent.click(toggle);
  expect(screen.queryByRole("complementary")).toBeNull();
  fireEvent.click(toggle);
  expect(screen.getByRole("complementary")).toBeTruthy();
  fireEvent.click(home);
  expect(context.navigate).toHaveBeenCalledWith("sessions");
  const navigation = within(
    screen.getByRole("navigation", { name: "Main navigation" }),
  );
  for (const name of [
    "Sessions",
    "Workflows",
    "Library",
    "Activity",
    "Settings",
  ])
    expect(navigation.getByRole("button", { name })).toBeTruthy();
});

it("exposes status actions in the global footer without the removed explore card", () => {
  const context = show();
  const status = within(screen.getByRole("contentinfo"));
  expect(status.getByRole("button", { name: "Workspace" })).toBeTruthy();
  expect(
    status.getByRole("button", { name: /^Conversation context window/ }),
  ).toBeTruthy();
  fireEvent.click(status.getByRole("button", { name: "Local service" }));
  expect(context.setShowConnection).toHaveBeenCalledWith(true);
  expect(
    screen.queryByRole("button", { name: /Explore ZeekAgent/ }),
  ).toBeNull();
  expect(screen.queryByText("CORE", { exact: true })).toBeNull();
});
