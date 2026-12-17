// @vitest-environment jsdom
import type { ReactNode } from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/bridge/channel-client", () => ({
  request: vi.fn(async () => ({
    status: 200,
    headers: {},
    data: { items: [] },
  })),
}));
vi.mock("../src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
vi.mock("../src/features/conversation/Composer", () => ({
  Composer: () => null,
}));
vi.mock("../src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: false,
    run: {},
    messages: [],
    invocations: [],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    revision: 0,
  }),
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
});

function setup(overrides: Parameters<typeof clientContext>[0] = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    selectedSessionId: "",
    connected: false,
    ...overrides,
  });
  if (context.selectedSessionId)
    context.api.set(
      "getSession",
      { path: { session_id: context.selectedSessionId } },
      { id: context.selectedSessionId },
    );
  const ui = () => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context }}>
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui());
  return {
    context,
    update: (patch: typeof overrides) => {
      Object.assign(context, patch);
      view.rerender(ui());
    },
  };
}

it.each([false, true])(
  "shows connection progress without an action while connecting (stream ready: %s)",
  (connected) => {
    setup({ connected, connecting: true });
    expect(screen.getByRole("status").textContent).toContain("Connecting");
    expect(screen.queryByRole("button", { name: "Connect" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Open folder" })).toBeNull();
    expect(
      screen.queryByText("Connect to CoreService to open your workspace."),
    ).toBeNull();
  },
);

it("explains the wait during an offline database upgrade", () => {
  const { update } = setup({ connected: false, connecting: true, upgradingDatabase: true });
  expect(screen.getByRole("status").textContent).toContain("Upgrading the local database");
  update({ upgradingDatabase: false });
  expect(screen.getByRole("status").textContent).toContain("Connecting");
});

it("opens connection settings when disconnected", () => {
  const { context } = setup();
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(context.setShowConnection).toHaveBeenCalledWith(true);
});

it.each(["", "workspace-1"])(
  "shows only the welcome content once connected (workspace: %s)",
  (workspaceId) => {
    const { update } = setup({ connecting: true, workspaceId });
    expect(screen.getByRole("status")).toBeTruthy();
    update({ connected: true, connecting: false });
    expect(screen.queryByRole("status")).toBeNull();
    expect(
      screen.getByRole("heading", { name: "What are we building?" }),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Open folder" })).toBeNull();
  },
);

it("restores connection settings after connection failure", () => {
  const { context, update } = setup({ connecting: true });
  update({
    connecting: false,
    connectionError: new Error("Connection refused"),
  });
  expect(screen.queryByRole("status")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Connect" }));
  expect(context.setShowConnection).toHaveBeenCalledWith(true);
});

it("does not offer to change workspace in an existing empty session", async () => {
  setup({ selectedSessionId: "existing", connected: true });
  expect(
    await screen.findByRole("heading", { name: "What are we building?" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Open folder" })).toBeNull();
});
