// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { SettingsHarness } from "./helpers/settings-harness";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => ({
  ...bridge,
  desktopAvailable: () => false,
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
});
const limits = {
  concurrent_runs: 5,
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
        <SettingsHarness theme="dark" setTheme={() => {}} />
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

it("has no default agent mode setting or implicit setting write", () => {
  show();
  expect(
    screen.queryByRole("button", { name: "Default agent mode" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(bridge.request).not.toHaveBeenCalled();
});

it("saves the single child concurrency limit independently of model capacity", async () => {
  show({
    limits: { ...limits, subagents_per_run: 2 },
  });
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen.queryByRole("textbox", { name: "Default for new sessions" }),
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
it("saves task capacity without changing model or child capacity", async () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Concurrent tasks" }),
    {
      target: { value: "4" },
    },
  );
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
      headers: { "If-Match": '"1"' },
      body: { limits: { ...limits, concurrent_runs: 4 } },
    }),
  );
});

it("discards a local draft to the latest settings and version after an external edit", async () => {
  const { api } = show();
  fireEvent.click(screen.getByRole("tab", { name: "Retention" }));
  const input = screen.getByRole("spinbutton", { name: "Event retention days" }) as HTMLInputElement;
  fireEvent.change(input, { target: { value: "14" } });
  act(() => api.set("getServiceSettings", {}, { version: 3, limits: { ...limits, event_retention_days: 30 } }));
  expect(input.value).toBe("14");
  fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  expect(input.value).toBe("30");
  fireEvent.change(input, { target: { value: "15" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() => expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
    headers: { "If-Match": '"3"' },
    body: { limits: { ...limits, event_retention_days: 15 } },
  }));
});

it.each(["reconnected", "newer revision"])("ignores a late save after a %s service settings update", async (reason) => {
  const { api, notice } = show();
  let finish: () => void = () => {};
  bridge.request.mockImplementationOnce(() => new Promise((resolve) => {
    finish = () => resolve({ data: { version: 2, limits: { ...limits, event_retention_days: 14 } } });
  }));
  fireEvent.click(screen.getByRole("tab", { name: "Retention" }));
  const input = screen.getByRole("spinbutton", { name: "Event retention days" }) as HTMLInputElement;
  fireEvent.change(input, { target: { value: "14" } });
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  expect(bridge.request).toHaveBeenCalledOnce();
  const reconnected = reason === "reconnected";
  const current = { version: reconnected ? 1 : 3, limits: { ...limits, event_retention_days: 30 } };
  await act(async () => {
    if (reconnected) api.clear();
    api.set("getServiceSettings", {}, current);
    finish();
  });
  expect(api.snapshot(api.key("getServiceSettings")).data).toEqual(current);
  if (reconnected) {
    expect(notice).not.toHaveBeenCalled();
    expect(input.value).toBe("14");
    fireEvent.click(screen.getByRole("button", { name: "Discard changes" }));
  }
  expect(input.value).toBe("30");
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
    screen.queryByRole("spinbutton", { name: "Recent turns to keep" }),
  ).toBeNull();
  expect(
    screen.queryByRole("spinbutton", { name: "Fact boundary turns" }),
  ).toBeNull();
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
  expect(screen.queryByRole("button", { name: "Save changes" })).toBeNull();
  expect(screen.queryByText("Service defaults. Save changes to apply these settings.")).toBeNull();
});

it("shows only supported execution controls", () => {
  show({ context: { automatic_compression: true } });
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
