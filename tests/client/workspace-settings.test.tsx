// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
import { WorkspaceSettings } from "../../apps/studio/src/features/settings/WorkspaceSettings";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const workspace = {
  id: "w1",
  name: "Game studio",
  root_path: "C:\\Games",
  version: 4,
};
const configuration = {
  version: 9,
  effective: {
    execution_mode: "trusted_local",
    model_ref: "p1/fast-model",
    default_model_ref: "p1/service-model",
    context: { automatic_compression: true, tool_preview_chars: 2000 },
    memory: { automatic_extraction: false, retrieval_enabled: true },
  },
  source_layers: [
    {
      scope: "workspace_zeek",
      qualified_name: "workspace:settings",
      path: "C:\\Games\\.zeek\\config.yaml",
      writable: true,
    },
  ],
  diagnostics: [],
};

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockImplementation(() => new Promise(() => {}));
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
  vi.clearAllMocks();
});
function show({ empty = false, loaded = true } = {}) {
  const context = clientContext({ workspaceId: empty ? "" : "w1" });
  if (loaded)
    context.api.set(
      "listWorkspaces",
      {},
      {
        items: empty
          ? []
          : [workspace, { ...workspace, id: "w2", name: "Other project" }],
      },
    );
  context.api.set("getWorkspace", { path: { workspace_id: "w1" } }, workspace);
  if (loaded)
    context.api.set(
      "getWorkspaceConfiguration",
      { path: { workspace_id: "w1" } },
      configuration,
    );
  context.api.set(
    "listProviders",
    { query: { workspace_id: "w1" } },
    {
      items: [
        {
          id: "p1",
          enabled: true,
          definition: {
            name: "Local provider",
            model_profiles: [{ name: "fast-model" }],
          },
        },
      ],
    },
  );
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <WorkspaceSettings />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { ...view, context };
}

it("uses a searchable workspace menu aligned to its trigger and loads the chosen workspace", async () => {
  show();
  const trigger = screen.getByRole("button", { name: "Workspace" });
  vi.spyOn(trigger, "getBoundingClientRect").mockReturnValue({
    x: 80,
    y: 80,
    left: 80,
    right: 560,
    top: 80,
    bottom: 114,
    width: 480,
    height: 34,
    toJSON: () => ({}),
  });
  fireEvent.click(trigger);
  expect(
    screen.getByRole("listbox", { name: "Workspace" }).parentElement?.style
      .width,
  ).toBe("480px");
  fireEvent.change(screen.getByRole("textbox", { name: "Search workspaces" }), {
    target: { value: "Other" },
  });
  fireEvent.click(screen.getByRole("option", { name: "Other project" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("getWorkspaceConfiguration", {
      path: { workspace_id: "w2" },
    }),
  );
  expect(screen.queryByText("fast-model · Local provider")).toBeNull();
});

it("shows readable effective settings and keeps full configuration and sources behind disclosure", () => {
  const { container } = show();
  expect(screen.getByText("fast-model · Local provider")).toBeTruthy();
  expect(screen.getByText("Trusted local")).toBeTruthy();
  expect(screen.queryByText("Agent mode")).toBeNull();
  expect(screen.getByText("Automatic compression")).toBeTruthy();
  expect(
    screen.getByText("Configuration sources").closest("details")?.open,
  ).toBe(false);
  expect(
    screen.getByText("Advanced configuration").closest("details")?.open,
  ).toBe(false);
  expect(container.querySelector(".settings-summary-grid")).toBeTruthy();
  expect(screen.getByText("C:\\Games\\.zeek\\config.yaml")).toBeTruthy();
});

it("keeps workspace operations visible and preserves the separate workspace and configuration versions", () => {
  const { context } = show();
  fireEvent.click(
    screen.getByRole("button", { name: "Edit workspace configuration" }),
  );
  expect(context.openAction).toHaveBeenLastCalledWith(
    expect.objectContaining({
      operation: "patchWorkspaceConfiguration",
      initial: {},
      options: { path: { workspace_id: "w1" }, headers: { "If-Match": '"9"' } },
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Rename workspace" }));
  expect(context.openAction).toHaveBeenLastCalledWith(
    expect.objectContaining({
      operation: "patchWorkspace",
      initial: { name: "Game studio" },
      options: { path: { workspace_id: "w1" }, headers: { "If-Match": '"4"' } },
    }),
  );
  for (const name of ["Add workspace", "Export workspace", "Import workspace"])
    expect(
      screen.getByRole("button", { name }).querySelector(".sr-only"),
    ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Manage workspaces" }),
  ).toBeNull();
});

it("explains an empty workspace inventory without displaying configuration controls", () => {
  show({ empty: true });
  expect(screen.getByText("No workspaces yet")).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Edit workspace configuration" }),
  ).toBeNull();
});

it("shows loading state without inventing effective defaults", () => {
  show({ loaded: false });
  expect(screen.getByText("Loading workspaces...")).toBeTruthy();
  expect(screen.queryByText("Trusted local")).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Edit workspace configuration" }),
  ).toBeNull();
});

it("reports configuration failure with a retry action instead of an empty JSON overview", async () => {
  const { context } = show();
  bridge.request.mockRejectedValueOnce(
    new Error("Configuration is unavailable."),
  );
  await context.api
    .read("getWorkspaceConfiguration", { path: { workspace_id: "w1" } }, true)
    .catch(() => {});
  expect(await screen.findByText("Configuration is unavailable.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Retry configuration" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledTimes(2));
});
