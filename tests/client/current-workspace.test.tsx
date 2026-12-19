// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { CurrentWorkspace } from "../../apps/studio/src/features/workspaces/CurrentWorkspace";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { request } from "../../packages/desktop-bridge/channel-client";
import { translate } from "../../packages/design-system/i18n";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));

const workspaces = [
  { id: "alpha", name: "Alpha", root_path: "C:/Projects/Alpha" },
  { id: "beta", name: "Beta", root_path: "C:/Projects/Beta" },
];

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function mount(context = clientContext(), rows = workspaces) {
  return render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <CurrentWorkspace workspaces={rows} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("shows the selected workspace for a new conversation with its path available", () => {
  mount(
    clientContext({
      selectedSessionId: "",
      workspaceId: "alpha",
      connected: false,
    }),
  );
  const current = screen.getByRole("group", { name: "Current workspace" });
  expect(current.textContent).toBe("Alpha");
  expect(current.getAttribute("data-tooltip")).toBe("C:/Projects/Alpha");
});

it("distinguishes an unassigned draft from the All workspaces list filter", () => {
  mount(
    clientContext({ selectedSessionId: "", workspaceId: "", connected: false }),
  );
  expect(screen.getByText("No workspace")).toBeTruthy();
  expect(screen.queryByText("All workspaces")).toBeNull();
});

it("shows the open session workspace even when the filter selects another workspace", () => {
  const context = clientContext({ workspaceId: "alpha", connected: false });
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", workspace_id: "beta" },
  );
  mount(context);
  expect(
    screen.getByRole("group", { name: "Current workspace" }).textContent,
  ).toBe("Beta");
});

it("keeps an unassigned session separate from the selected workspace filter", () => {
  const context = clientContext({ workspaceId: "alpha", connected: false });
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", workspace_id: null },
  );
  mount(context);
  expect(screen.getByText("No workspace")).toBeTruthy();
  expect(screen.queryByText("Alpha")).toBeNull();
});

it("does not flash the draft workspace while the selected session is loading", async () => {
  const context = clientContext({ workspaceId: "alpha", connected: false });
  mount(context);
  expect(screen.getByText("Loading workspace…")).toBeTruthy();
  expect(screen.queryByText("Alpha")).toBeNull();
  await act(async () =>
    context.api.set(
      "getSession",
      { path: { session_id: "s1" } },
      { id: "s1", workspace_id: "beta" },
    ),
  );
  expect(screen.getByText("Beta")).toBeTruthy();
});

it("loads a session workspace outside the listed page and shows its distinguishing path", async () => {
  const context = clientContext({ workspaceId: "alpha" });
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", workspace_id: "archived" },
  );
  vi.mocked(request).mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      id: "archived",
      name: "Alpha",
      root_path: "D:/Archive/Alpha",
      archived: true,
    },
  });
  mount(context);
  await waitFor(() =>
    expect(
      screen
        .getByRole("group", { name: "Current workspace" })
        .getAttribute("data-tooltip"),
    ).toBe("D:/Archive/Alpha"),
  );
  expect(request).toHaveBeenCalledWith("getWorkspace", {
    path: { workspace_id: "archived" },
  });
});

it("reports an unavailable workspace instead of treating it as an unassigned session", async () => {
  const context = clientContext();
  context.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", workspace_id: "removed" },
  );
  vi.mocked(request).mockRejectedValue(
    new ServiceError({
      code: "not_found",
      message: "Workspace not found.",
      retryable: false,
      status: 404,
    }),
  );
  mount(context);
  expect(await screen.findByText("Workspace unavailable")).toBeTruthy();
  expect(screen.queryByText("No workspace")).toBeNull();
});

it("preserves user workspace names while translating the accessible workspace label", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh-CN" }),
  );
  mount(
    clientContext({
      selectedSessionId: "",
      workspaceId: "alpha",
      connected: false,
    }),
    [{ id: "alpha", name: "Build", root_path: "C:/Projects/Build" }],
  );
  expect(
    screen.getByRole("group", { name: translate("Current workspace", "zh-CN") })
      .textContent,
  ).toBe("Build");
});
