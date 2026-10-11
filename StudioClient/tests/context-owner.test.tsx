// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ContextPanel } from "../src/features/conversation/ContextPanel";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../src/bridge/protocol";
import type { RecordValue } from "../src/state/records";

afterEach(() => {
  cleanup();
  localStorage.clear();
});
const children: RecordValue[] = [
  {
    id: "main",
    kind: "main_agent",
    agent_ref: "builtin:build",
    status: "running",
  },
  {
    id: "child-a",
    kind: "subagent",
    agent_ref: "builtin:tester",
    status: "succeeded",
    created_at: "2026-10-11T12:00:00Z",
  },
  {
    id: "child-b",
    kind: "subagent",
    agent_ref: "builtin:tester",
    status: "running",
    created_at: "2026-10-11T12:05:00Z",
  },
];
function setup(invocationId?: string) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext({ connected: false });
  client.api.set(
    "getSessionContext",
    { path: { session_id: "s" } },
    { version: 7, invocation_id: "child-b", model_ref: "session-latest-child" },
  );
  client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "main" } },
    {
      version: 2,
      invocation_id: "main",
      estimated_input_tokens: 1234,
      model_ref: "main-model",
    },
  );
  client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "child-a" } },
    {
      version: 31,
      invocation_id: "child-a",
      estimated_input_tokens: 321,
      model_ref: "child-model",
    },
  );
  const tree = (
    sessionId: string,
    invocations: RecordValue[],
    requested = invocationId,
  ) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ContextPanel
          sessionId={sessionId}
          invocationId={requested}
          invocations={invocations}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(tree("s", children));
  return {
    client,
    rerender: (
      sessionId = "s",
      invocations = children,
      requested = invocationId,
    ) => view.rerender(tree(sessionId, invocations, requested)),
  };
}
function select(name: string) {
  fireEvent.click(screen.getByRole("tab", { name }));
}
it("keeps main context as the default and distinguishes repeated child invocations", () => {
  const { client } = setup();
  expect(screen.getByRole("tablist", { name: "Context owner" })).toBeTruthy();
  expect(
    screen
      .getByRole("tab", { name: "Main Agent" })
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(screen.queryByRole("button", { name: "Context owner" })).toBeNull();
  expect(screen.getByText("main-model")).toBeTruthy();
  expect(screen.queryByText("session-latest-child")).toBeNull();
  select("tester · 1");
  expect(screen.getByText("child-model")).toBeTruthy();
  expect(screen.queryByText("main-model")).toBeNull();
  expect(screen.queryByRole("button", { name: "Clear context" })).toBeNull();
  select("Main Agent");
  fireEvent.click(screen.getByRole("button", { name: "Clear context" }));
  expect(client.openAction).toHaveBeenCalledWith(
    expect.objectContaining({
      operation: "clearContext",
      initial: { expected_context_version: 7 },
      options: expect.objectContaining({ path: { session_id: "s" } }),
    }),
  );
});
it("preserves a selected child when new children arrive and resets on a session change", () => {
  const view = setup();
  select("tester · 1");
  view.rerender("s", [
    ...children,
    { id: "child-c", kind: "subagent", agent_ref: "reviewer" },
  ]);
  expect(screen.getByText("child-model")).toBeTruthy();
  view.client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "other-main-id" } },
    { model_ref: "other-main" },
  );
  view.rerender("other", [{ id: "other-main-id", kind: "main_agent" }]);
  expect(screen.getByText("other-main")).toBeTruthy();
  expect(screen.queryByText("child-model")).toBeNull();
});
it("honors an explicit invocation and allows returning to main context", () => {
  setup("child-a");
  expect(screen.getByText("child-model")).toBeTruthy();
  select("Main Agent");
  expect(screen.getByText("main-model")).toBeTruthy();
});
it("never displays a session's latest child snapshot under the main Agent label", () => {
  const view = setup();
  view.rerender(
    "s",
    children.filter((item) => item.id !== "main"),
  );
  expect(
    screen.getByText("Main Agent context is not available yet."),
  ).toBeTruthy();
  expect(screen.queryByText("session-latest-child")).toBeNull();
  expect(screen.queryByText("Effective context")).toBeNull();
});
it("switches Agent tabs with arrow keys and Home or End while keeping the panel associated", () => {
  setup();
  const main = screen.getByRole("tab", { name: "Main Agent" });
  const first = screen.getByRole("tab", { name: "tester · 1" });
  const last = screen.getByRole("tab", { name: "tester · 2" });
  main.focus();
  fireEvent.keyDown(main, { key: "ArrowRight" });
  expect(document.activeElement).toBe(first);
  expect(first.getAttribute("aria-selected")).toBe("true");
  expect(screen.getByText("child-model")).toBeTruthy();
  const panel = screen.getByRole("tabpanel");
  expect(first.getAttribute("aria-controls")).toBe(panel.id);
  expect(panel.getAttribute("aria-labelledby")).toBe(first.id);
  expect(
    screen.getAllByRole("tab").filter((tab) => tab.tabIndex === 0),
  ).toEqual([first]);
  fireEvent.keyDown(first, { key: "End" });
  expect(document.activeElement).toBe(last);
  expect(last.getAttribute("aria-selected")).toBe("true");
  fireEvent.keyDown(last, { key: "ArrowRight" });
  expect(document.activeElement).toBe(main);
  fireEvent.keyDown(main, { key: "ArrowLeft" });
  expect(document.activeElement).toBe(last);
  fireEvent.keyDown(last, { key: "Home" });
  expect(document.activeElement).toBe(main);
  expect(screen.getByText("main-model")).toBeTruthy();
});
it("keeps an unresolved selected Agent visible and exposes owner status without a dropdown", () => {
  setup("missing");
  const selected = screen.getByRole("tab", { name: "Selected Agent" });
  expect(selected.getAttribute("aria-selected")).toBe("true");
  expect(selected.getAttribute("data-tooltip")).toContain("missing");
  expect(
    screen
      .getByRole("tab", { name: "tester · 2" })
      .getAttribute("aria-description"),
  ).toContain("running");
  select("Main Agent");
  expect(screen.getByText("main-model")).toBeTruthy();
});
it("does not use an invocation revision when the session mutation version is unavailable", () => {
  const { client } = setup();
  act(() =>
    client.api.set("getSessionContext", { path: { session_id: "s" } }, {}),
  );
  expect(screen.getByText("main-model")).toBeTruthy();
  expect(
    (screen.getByRole("button", { name: "Clear context" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(
    (
      screen.getByRole("button", {
        name: "Preview compression",
      }) as HTMLButtonElement
    ).disabled,
  ).toBe(true);
});
it("clears an Agent discovery error when the live inventory supplies the missing Agent", async () => {
  const view = setup("missing");
  vi.spyOn(view.client.api, "read").mockImplementation(async (operation) => {
    if (operation === "getInvocation")
      throw new Error("Temporary discovery failure");
    return {};
  });
  view.client.connected = true;
  view.rerender();
  await waitFor(() =>
    expect(screen.getByText("Some Agents could not be loaded.")).toBeTruthy(),
  );
  view.rerender("s", [
    ...children,
    { id: "missing", kind: "subagent", agent_ref: "reviewer" },
  ]);
  await waitFor(() =>
    expect(screen.queryByText("Some Agents could not be loaded.")).toBeNull(),
  );
});
it("shows an uncaptured child without relabeling main data as its context", () => {
  const { client } = setup();
  client.api.set(
    "getInvocationContext",
    { path: { invocation_id: "child-b" } },
    {
      kind: "projection",
      invocation_id: "child-b",
      estimated_input_tokens: null,
    },
  );
  select("tester · 2");
  expect(
    screen.getByText("This Agent has not sent a model request yet."),
  ).toBeTruthy();
  expect(screen.queryByText("main-model")).toBeNull();
  expect(screen.queryByText("Effective context")).toBeNull();
});
it("shows a load failure with retry and does not expose stale mutation controls", async () => {
  const { client } = setup();
  const snapshot = client.api.snapshot;
  const errorState = {
    loaded: true,
    loading: false,
    error: new ServiceError({
      code: "unavailable",
      message: "Unavailable",
      retryable: true,
    }),
    data: { version: 7, model_ref: "stale" },
  };
  vi.spyOn(client.api, "snapshot").mockImplementation((key) =>
    key.startsWith("getInvocationContext:") ? errorState : snapshot(key),
  );
  act(() =>
    client.api.set("getSessionContext", { path: { session_id: "s" } }, {}),
  );
  expect(screen.getByRole("alert").textContent).toContain(
    "Unable to load this Agent's context.",
  );
  expect(screen.queryByRole("button", { name: "Clear context" })).toBeNull();
  expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
});
