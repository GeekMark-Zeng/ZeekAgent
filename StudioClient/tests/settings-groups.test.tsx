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
  run_active_seconds: 3600,
  event_retention_days: 7,
  checkpoints_per_thread: 100,
  upgrade_backups: 5,
};
function show() {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ connected: false });
  context.api.set("getServiceSettings", {}, { version: 1, limits });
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
}
it("separates execution limits from data retention settings", () => {
  show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen.getByRole("spinbutton", { name: "Tool timeout seconds" }),
  ).toBeTruthy();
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
