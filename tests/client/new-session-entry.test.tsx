// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { ClientContext } from "../../apps/studio/src/state/client-context";
import type { RecordValue } from "../../packages/client-core/records";
vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Session</div>,
}));
beforeEach(() => vi.stubGlobal("innerWidth", 1440));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const projects = [
  { id: "w1", name: "First project", created_at: "2026-10-01T00:00:00Z" },
  { id: "w2", name: "Second project", created_at: "2026-10-02T00:00:00Z" },
];

function show(
  context = clientContext({ connected: false, selectedSessionId: "" }),
  workspaces: RecordValue[] = projects,
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  context.api.set("listWorkspaces", {}, { items: workspaces });
  const ui = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui());
  return { context, refresh: () => view.rerender(ui()) };
}

const start = (context: ClientContext, workspaceId: string) => {
  fireEvent.click(screen.getByRole("button", { name: "New session" }));
  expect(context.openAction).not.toHaveBeenCalled();
  expect(context.startSessionDraft).toHaveBeenCalledExactlyOnceWith(
    workspaceId,
  );
};

it("opens a workspace-free draft only when there are no active workspace records", () => {
  const { context } = show(undefined, []);
  start(context, "");
});

it("uses the workspace of the currently viewed conversation before the list filter", () => {
  const context = clientContext({ connected: false, workspaceId: "w2" });
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    {
      id: "s1",
      workspace_id: "w1",
    },
  );
  show(context);
  start(context, "w1");
});

it("uses recent conversation activity instead of workspace creation or response order", () => {
  const context = clientContext({ connected: false, selectedSessionId: "" });
  context.api.set(
    "listSessions",
    { query: {} },
    {
      items: [
        { id: "a", workspace_id: "w1", updated_at: "2026-10-25T00:00:00Z" },
        { id: "b", workspace_id: "w2", updated_at: "2026-10-20T00:00:00Z" },
        { id: "c", workspace_id: null, updated_at: "2026-10-26T00:00:00Z" },
      ],
    },
  );
  show(context);
  start(context, "w1");
});

it("uses the selected session's listed workspace while its full record is still loading", () => {
  const context = clientContext({ connected: false, workspaceId: "w2" });
  context.api.set(
    "listSessions",
    { query: {} },
    {
      items: [{ id: "s1", title: "Selected conversation", workspace_id: "w1" }],
    },
  );
  show(context);
  start(context, "w1");
});

it("remembers a visited workspace after returning to All workspaces and across remounts", () => {
  const { context, refresh } = show(
    clientContext({
      connected: false,
      workspaceId: "w1",
      selectedSessionId: "",
    }),
  );
  context.workspaceId = "";
  refresh();
  cleanup();
  const next = show();
  start(next.context, "w1");
});

it("does not reuse a remembered workspace from another service", () => {
  show(
    clientContext({
      connected: false,
      workspaceId: "w1",
      selectedSessionId: "",
    }),
  );
  cleanup();
  const { context } = show(
    clientContext({
      connected: false,
      selectedSessionId: "",
      endpoint: "http://127.0.0.1:9999",
    }),
  );
  start(context, "w2");
});

it("retains the built-in service preference when its loopback port changes", () => {
  const serviceConnection = {
    mode: "managed" as const,
    endpoint: "http://127.0.0.1:8001",
    data_dir: "C:/Data/Core",
    log_path: null,
  };
  show(
    clientContext({
      connected: false,
      selectedSessionId: "",
      workspaceId: "w1",
      serviceConnection,
    }),
  );
  cleanup();
  const { context } = show(
    clientContext({
      connected: false,
      selectedSessionId: "",
      endpoint: "http://127.0.0.1:8002",
      serviceConnection: {
        ...serviceConnection,
        endpoint: "http://127.0.0.1:8002",
      },
    }),
  );
  start(context, "w1");
});

it("falls back to an active record when the more recent workspaces were archived or deleted", () => {
  const { context } = show(undefined, [
    projects[0],
    { ...projects[1], archived: true },
    { id: "deleted", deleted_at: "2026-10-26T00:00:00Z" },
  ]);
  start(context, "w1");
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
