// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { SettingsPage } from "../src/features/settings/SettingsPage";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => ({
  ...bridge,
  desktopAvailable: () => false,
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
});
const limits = {
  subagents_per_run: 5,
  concurrent_model_requests: 10,
  tool_timeout_seconds: 120,
  event_retention_days: 7,
  checkpoints_per_thread: 100,
  database_backups: 5,
};
function show(
  overrides: Record<string, unknown> = {},
  agents: Record<string, unknown>[] = [],
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set("listAgents", {}, { items: agents });
  context.api.set(
    "getServiceSettings",
    {},
    {
      version: 1,
      limits,
      pipeline: {
        enabled: true,
        intent: "auto",
        verification: {
          enabled: true,
          automatic: true,
          max_repairs: 3,
          checks: [],
        },
      },
      context: {
        automatic_compression: true,
        trigger_fraction: 0.85,
        recent_turns: 20,
        summary_chunk_tokens: 8192,
      },
      exports: {
        max_bytes: 67108864,
        gist_file_bytes: 1048576,
        preview_ttl_seconds: 1800,
      },
      working_copies: { max_file_bytes: 67108864 },
      permissions: {
        automatic_level: "workspace_full",
        max_level: "full",
        allowed_tools: null,
      },
      ...overrides,
    },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { version: 2, limits: { ...limits, event_retention_days: 14 } },
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <SettingsPage theme="dark" setTheme={() => {}} />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
it("separates execution limits from data retention settings", () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen.getByRole("spinbutton", { name: "Tool timeout seconds" }),
  ).toBeTruthy();
  expect(
    screen.queryByRole("spinbutton", { name: "Run active seconds" }),
  ).toBeNull();
  expect(
    screen.queryByRole("spinbutton", { name: "Event retention days" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("tab", { name: "Retention" }));
  expect(
    screen.getByRole("spinbutton", { name: "Event retention days" }),
  ).toBeTruthy();
  expect(
    screen.queryByRole("spinbutton", { name: "Tool timeout seconds" }),
  ).toBeNull();
});

it("shows Build when the default is unset without saving on page load", () => {
  show({ default_agent: null });
  expect(
    screen.getByRole("button", { name: "Default agent mode" }).textContent,
  ).toContain("Build");
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
});

it("saves a default mode only after confirmation and leaves existing sessions alone", async () => {
  const context = show({ default_agent: null });
  const refresh = vi.spyOn(context.api, "refresh");
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { version: 2, default_agent: "ultrabuild" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Default agent mode" }));
  expect(screen.queryByRole("option", { name: "Choose mode" })).toBeNull();
  fireEvent.click(screen.getByRole("option", { name: "UltraBuild" }));
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledExactlyOnceWith(
      "patchServiceSettings",
      {
        headers: { "If-Match": '"1"' },
        body: { default_agent: "ultrabuild" },
      },
    ),
  );
  expect(refresh).toHaveBeenCalledWith("getWorkspaceConfiguration");
  expect(
    screen.getByRole("button", { name: "Default agent mode" }).textContent,
  ).toContain("UltraBuild");
});

it("keeps an explicit custom default visible when its agent is unavailable", () => {
  show({ default_agent: "custom-main" });
  expect(
    screen.getByRole("button", { name: "Default agent mode" }).textContent,
  ).toContain("custom-main");
  fireEvent.click(screen.getByRole("button", { name: "Default agent mode" }));
  const current = screen.getByRole("option", {
    name: "custom-main",
  }) as HTMLButtonElement;
  expect(current.getAttribute("aria-selected")).toBe("true");
  expect(current.disabled).toBe(true);
  expect(bridge.request).not.toHaveBeenCalled();
});

it("offers configured main agents without exposing subagents as default modes", () => {
  show({ default_agent: "deepbuild" }, [
    {
      enabled: true,
      definition: { name: "custom-main", type: "main" },
      source: { scope: "user_zeek" },
    },
    {
      enabled: true,
      definition: { name: "reviewer", type: "subagent" },
      source: { scope: "user_zeek" },
    },
  ]);
  expect(
    screen.getByRole("button", { name: "Default agent mode" }).textContent,
  ).toContain("Build");
  fireEvent.click(screen.getByRole("button", { name: "Default agent mode" }));
  expect(screen.getByRole("option", { name: "custom-main" })).toBeTruthy();
  expect(screen.queryByRole("option", { name: "reviewer" })).toBeNull();
});

it("saves the single child concurrency limit independently of model capacity", async () => {
  show({
    default_agent: null,
    limits: { ...limits, subagents_per_run: 2 },
  });
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen.queryByRole("textbox", { name: "Default for new conversations" }),
  ).toBeNull();
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Concurrent subagents per task" }),
    { target: { value: "3" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
      headers: { "If-Match": '"1"' },
      body: {
        limits: { ...limits, subagents_per_run: 3 },
      },
    }),
  );
});
it("saving a retention edit preserves execution settings and the version precondition", async () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Retention" }));
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Event retention days" }),
    { target: { value: "14" } },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
      headers: { "If-Match": '"1"' },
      body: { limits: { ...limits, event_retention_days: 14 } },
    }),
  );
});

it("separates common execution controls from advanced tuning and uses switches", () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen
      .getByRole("switch", { name: "Automatic compression" })
      .getAttribute("aria-checked"),
  ).toBe("true");
  expect(screen.getByRole("button", { name: "Intent analysis" })).toBeTruthy();
  expect(
    screen.queryByRole("spinbutton", { name: "Summary chunk size" }),
  ).toBeNull();
  fireEvent.click(screen.getByText("Advanced context settings"));
  expect(
    screen.queryByRole("spinbutton", { name: "Summary chunk size" }),
  ).toBeNull();
  expect(screen.queryByText("Leave unchanged")).toBeNull();
});

it("displays export sizes in MiB and submits bytes while preserving hidden fields", async () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Data & recovery" }));
  const input = screen.getByRole("spinbutton", {
    name: "Maximum export size",
  }) as HTMLInputElement;
  expect(input.value).toBe("64");
  fireEvent.change(input, { target: { value: "96" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
      headers: { "If-Match": '"1"' },
      body: {
        exports: {
          max_bytes: 100663296,
          gist_file_bytes: 1048576,
          preview_ttl_seconds: 1800,
        },
      },
    }),
  );
});

it("shows session permission guidance without obsolete global defaults", () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Permissions" }));
  expect(
    screen.getByRole("heading", { name: "Session permissions" }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Automatic level" })).toBeNull();
  expect(screen.queryByText("Legacy permission defaults")).toBeNull();
});

it("hides suspended token quota controls while retaining execution settings", () => {
  show({ context: { automatic_compression: true, trigger_fraction: 0.29 } });
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  fireEvent.click(screen.getByText("Advanced context settings"));
  fireEvent.click(screen.getByText("Advanced verification settings"));
  for (const name of [
    "Compression threshold",
    "Summary chunk size",
    "Summary text target",
    "Intent output budget",
  ]) {
    expect(screen.queryByRole("spinbutton", { name })).toBeNull();
  }
  expect(
    screen.getByRole("switch", { name: "Automatic compression" }),
  ).toBeTruthy();
  expect(bridge.request).not.toHaveBeenCalled();
});
