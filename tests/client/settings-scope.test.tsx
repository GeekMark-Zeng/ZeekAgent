// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  ...bridge,
  desktopAvailable: () => false,
}));
vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => null,
}));
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  vi.stubGlobal("innerWidth", 1440);
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

async function show(overridden = false, directoryReady = true) {
  const client = clientContext({
    page: "settings",
    workspaceId: directoryReady ? "w1" : "",
    connected: false,
  });
  const workspace = { id: "w1", name: "Project A", root_path: "C:/project-a" };
  const user = {
    version: 1,
    memory: { top_k: 9, automatic_extraction: false, retrieval_enabled: true },
  };
  const configuration = {
    version: 4,
    inherited: user,
    effective: overridden
      ? { ...user, memory: { ...user.memory, top_k: 3 } }
      : user,
    overrides: overridden ? { memory: { top_k: 3 } } : {},
  };
  client.api.set("getServiceSettings", {}, user);
  if (directoryReady) client.api.set("listWorkspaces", {}, { items: [workspace] });
  client.api.set("getWorkspace", { path: { workspace_id: "w1" } }, workspace);
  client.api.set(
    "getWorkspaceConfiguration",
    { path: { workspace_id: "w1" } },
    configuration,
  );
  client.api.set("listProviders", {}, { items: [] });
  client.api.set(
    "listProviders",
    { query: { workspace_id: "w1" } },
    { items: [] },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: configuration,
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <App />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await act(() => vi.dynamicImportSettled());
  expect(screen.getByRole("tabpanel")).toBeTruthy();
  return client;
}

it("defaults settings to user scope even when a session workspace is selected", async () => {
  await show();
  const scope = within(screen.getByRole("group", { name: "Settings scope" }));
  expect(
    scope.getByRole("button", { name: "User" }).getAttribute("aria-pressed"),
  ).toBe("true");
  expect(screen.getByText("User settings")).toBeTruthy();
  expect(screen.queryByText("Project A")).toBeNull();
  fireEvent.click(scope.getByRole("button", { name: "Workspace" }));
  expect(
    scope
      .getByRole("button", { name: "Workspace" })
      .getAttribute("aria-pressed"),
  ).toBe("true");
  expect(screen.getByText("Workspace settings")).toBeTruthy();
  expect(screen.getAllByText("Project A").length).toBeGreaterThan(0);
});

it("explains paused workspace dispatch in the selected language", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  const client = await show();
  act(() => client.api.set("getHyperWorkspacePolicy", { path: { workspace_id: "w1" } }, {
    workspace_id: "w1", database_epoch: "epoch", version: 3, intake: "paused",
  }));
  fireEvent.click(screen.getByRole("tab", { name: "\u5de5\u4f5c\u533a" }));
  const tabs = document.querySelector(".settings-scope-tabs") as HTMLElement;
  fireEvent.click(within(tabs).getAllByRole("button")[1]);
  expect(await screen.findByRole("heading", { name: "\u63a5\u6536 HyperAgent \u7684\u65b0\u6d3e\u5de5" })).toBeTruthy();
  expect(screen.getByText("\u65b0\u6d3e\u5de5\u5728\u6b64\u7b49\u5f85\uff0c\u5df2\u6709\u4efb\u52a1\u53ef\u4ee5\u7ee7\u7eed\u8fd0\u884c\u3002")).toBeTruthy();
});

it("pauses new assignments only for the displayed workspace and can restore inheritance", async () => {
  const client = await show();
  const options = { path: { workspace_id: "w1" } };
  const policy = { workspace_id: "w1", version: 3, database_epoch: "epoch", intake: "inherit" };
  act(() => client.api.set("getHyperWorkspacePolicy", options, policy));
  fireEvent.click(screen.getByRole("tab", { name: "Workspace" }));
  expect(screen.queryByRole("switch", { name: "Accept new HyperAgent assignments" })).toBeNull();
  const scope = within(screen.getByRole("group", { name: "Settings scope" }));
  fireEvent.click(scope.getByRole("button", { name: "Workspace" }));
  const toggle = await screen.findByRole("switch", { name: "Accept new HyperAgent assignments" });
  expect(toggle.getAttribute("aria-checked")).toBe("true");
  bridge.request.mockImplementation(async (_name, request) => ({
    status: 200, headers: {}, data: {
      ...policy, intake: request.body.intake, version: request.body.intake === "paused" ? 4 : 5,
    },
  }));
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle.getAttribute("aria-checked")).toBe("false"));
  expect(bridge.request).toHaveBeenCalledWith("updateHyperWorkspacePolicy", expect.objectContaining({
    ...options, body: { intake: "paused", database_epoch: "epoch" },
    headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
  }));
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle.getAttribute("aria-checked")).toBe("true"));
  expect(bridge.request).toHaveBeenCalledWith("updateHyperWorkspacePolicy", expect.objectContaining({
    ...options, body: { intake: "inherit", database_epoch: "epoch" },
    headers: { "If-Match": '"4"', "Idempotency-Key": expect.any(String) },
  }));
});

it("selects the first active workspace when the directory arrives after opening workspace settings", async () => {
  const client = await show(false, false);
  const scope = within(screen.getByRole("group", { name: "Settings scope" }));
  fireEvent.click(scope.getByRole("button", { name: "Workspace" }));
  expect(document.querySelector(".breadcrumb")?.textContent).toContain("Select workspace");
  act(() => client.api.set("listWorkspaces", {}, {
    items: [
      { id: "archived", name: "Old project", archived: true },
      { id: "w1", name: "Project A", root_path: "C:/project-a" },
    ],
  }));
  await waitFor(() =>
    expect(document.querySelector(".breadcrumb")?.textContent).toBe("Project A/Workspace settings"),
  );
});

it("translates the active breadcrumb after switching to a named workspace", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  await show();
  const tabs = document.querySelector(".settings-scope-tabs") as HTMLElement;
  fireEvent.click(within(tabs).getAllByRole("button")[1]);
  await waitFor(() => expect(document.querySelector(".breadcrumb")?.textContent)
    .toContain("Project A/\u5de5\u4f5c\u533a\u8bbe\u7f6e"));
});

it("invalidates cached workspace inheritance after a user default changes", async () => {
  const client = await show();
  bridge.request.mockResolvedValueOnce({
    status: 200,
    headers: {},
    data: {
      version: 2,
      memory: {
        top_k: 9,
        automatic_extraction: false,
        retrieval_enabled: false,
      },
    },
  });
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  fireEvent.click(screen.getByRole("switch", { name: "Memory retrieval" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "patchServiceSettings",
      expect.anything(),
    ),
  );
  await waitFor(() =>
    expect(
      client.api.snapshot(
        client.api.key("getWorkspaceConfiguration", {
          path: { workspace_id: "w1" },
        }),
      ).loaded,
    ).toBe(false),
  );
});

it("cannot bypass the scope guard through the workspace configuration shortcut", async () => {
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  fireEvent.click(screen.getByRole("switch", { name: "Memory retrieval" }));
  fireEvent.click(screen.getByRole("tab", { name: "Workspace" }));
  expect(
    screen
      .getByRole("button", { name: "Edit workspace configuration" })
      .hasAttribute("disabled"),
  ).toBe(true);
  expect(
    screen
      .getByRole("button", { name: "Save changes" })
      .hasAttribute("disabled"),
  ).toBe(false);
});

it("keeps the workspace archive view scoped to the chosen project", async () => {
  const client = await show();
  client.api.set(
    "listSessions",
    { query: { workspace_id: "w1" } },
    {
      items: [
        {
          id: "a1",
          title: "Archived project A",
          workspace_id: "w1",
          archived: true,
        },
        {
          id: "a2",
          title: "Archived project B",
          workspace_id: "w2",
          archived: true,
        },
      ],
    },
  );
  fireEvent.click(
    within(screen.getByRole("group", { name: "Settings scope" })).getByRole(
      "button",
      { name: "Workspace" },
    ),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Archived sessions" }));
  expect(
    screen.getByRole("button", { name: "Archived project A" }),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Archived project B" }),
  ).toBeNull();
});

it("restores a single field to inheritance instead of saving a copy of the user value", async () => {
  await show(true);
  fireEvent.click(
    within(screen.getByRole("group", { name: "Settings scope" })).getByRole(
      "button",
      { name: "Workspace" },
    ),
  );
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  expect(
    screen
      .getByRole("spinbutton", { name: "Maximum results" })
      .getAttribute("value"),
  ).toBe("3");
  fireEvent.click(
    screen.getByRole("button", {
      name: "Reset Maximum results to user settings",
    }),
  );
  expect(
    screen
      .getByRole("spinbutton", { name: "Maximum results" })
      .getAttribute("value"),
  ).toBe("9");
  fireEvent.click(screen.getByRole("tab", { name: "Providers & models" }));
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchWorkspaceConfiguration", {
      path: { workspace_id: "w1" },
      headers: { "If-Match": '"4"' },
      body: { reset_fields: ["memory.top_k"] },
    }),
  );
});

it("saves only a changed workspace leaf and protects a pending draft from scope switching", async () => {
  await show();
  const scope = within(screen.getByRole("group", { name: "Settings scope" }));
  fireEvent.click(scope.getByRole("button", { name: "Workspace" }));
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  expect(
    screen
      .getByRole("spinbutton", { name: "Maximum results" })
      .getAttribute("value"),
  ).toBe("9");
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Maximum results" }),
    { target: { value: "12" } },
  );
  expect(
    scope.getByRole("button", { name: "User" }).hasAttribute("disabled"),
  ).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchWorkspaceConfiguration", {
      path: { workspace_id: "w1" },
      headers: { "If-Match": '"4"' },
      body: { memory: { top_k: 12 } },
    }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "patchServiceSettings",
    ),
  ).toBe(false);
});

it("keeps visual choices device-local while an unsaved workspace edit is pending", async () => {
  await show();
  const scope = within(screen.getByRole("group", { name: "Settings scope" }));
  fireEvent.click(scope.getByRole("button", { name: "Workspace" }));
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  fireEvent.change(screen.getByRole("spinbutton", { name: "Maximum results" }), { target: { value: "15" } });
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  fireEvent.click(screen.getByRole("radio", { name: "Lagoon Teal" }));
  expect(document.documentElement.dataset.palette).toBe("lagoon");
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("tab", { name: "Memory" }));
  expect(screen.getByRole("spinbutton", { name: "Maximum results" }).getAttribute("value")).toBe("15");
});
