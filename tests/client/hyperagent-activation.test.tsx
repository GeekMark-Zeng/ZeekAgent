// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { HyperAgentPage } from "../../apps/studio/src/features/hyperagent/HyperAgentPage";
import { SettingsPage } from "../../apps/studio/src/features/settings/SettingsPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), desktopAvailable: () => false }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => { cleanup(); localStorage.clear(); vi.resetAllMocks(); });
const ok = (data: unknown) => ({ status: 200, headers: {}, data });

it("recovers the last edit in a new renderer even if the previous window never delivered pagehide", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  bridge.request.mockImplementation(async (op) => op === "getHyperAgent"
    ? ok({ enabled: false, database_epoch: "restart", config_revision: 2 })
    : ok({ items: [] }));
  const first = render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <HyperAgentPage />
  </ClientTestContext></PreferencesProvider>);
  const message = "Review the Harbor delivery checklist.";
  fireEvent.change(await within(first.container).findByRole("textbox", { name: "Message HyperAgent" }),
    { target: { value: message } });
  vi.resetModules();
  const [{ HyperAgentPage: NewPage }, { ClientTestContext: Context, clientContext: client }, { PreferencesProvider: Prefs }] =
    await Promise.all([import("../../apps/studio/src/features/hyperagent/HyperAgentPage"), import("./client-test-context"),
      import("../../apps/studio/src/preferences")]);
  const second = render(<Prefs><Context value={client()}><NewPage /></Context></Prefs>);
  const restored = await within(second.container).findByRole("textbox", { name: "Message HyperAgent" });
  expect((restored as HTMLTextAreaElement).value).toBe(message);
  expect(bridge.request.mock.calls.filter(([op]) => op === "createHyperObjective")).toHaveLength(0);
});

it("edits the global switch from user settings without changing workspace dispatch", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  let enabled = true;
  bridge.request.mockImplementation(async (op) => {
    if (op === "updateHyperAgent") enabled = false;
    if (op === "getHyperAgent" || op === "updateHyperAgent") {
      return ok({ enabled, database_epoch: "db", config_revision: enabled ? 3 : 4, dispatch_enabled: true });
    }
    return ok({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={clientContext()}>
    <SettingsPage category="General" theme="system" setTheme={vi.fn()} />
  </ClientTestContext></PreferencesProvider>);
  const toggle = await screen.findByRole("switch", { name: "Enable HyperAgent" });
  await waitFor(() => expect(toggle.getAttribute("aria-checked")).toBe("true"));
  fireEvent.click(toggle);
  await waitFor(() => expect(toggle.getAttribute("aria-checked")).toBe("false"));
  expect(bridge.request).toHaveBeenCalledWith("updateHyperAgent", expect.objectContaining({
    body: { database_epoch: "db", enabled: false },
    headers: { "If-Match": '"3"', "Idempotency-Key": expect.any(String) },
  }));
});

it("keeps a paused draft editable and sends it only after the user re-enables coordination", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  const state = { enabled: false, database_epoch: "db", config_revision: 4, dispatch_enabled: true };
  bridge.request.mockImplementation(async (op) => {
    if (op === "getHyperAgent") return ok(state);
    if (op === "createHyperObjective") return ok({ objective_id: "ship", input_revision: 1 });
    return ok({ items: [] });
  });
  render(<PreferencesProvider><ClientTestContext value={client}><HyperAgentPage /></ClientTestContext></PreferencesProvider>);
  const input = await screen.findByRole("textbox", { name: "Message HyperAgent" }) as HTMLTextAreaElement;
  fireEvent.change(input, { target: { value: "Check the delivery." } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect((screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement).disabled).toBe(true);
  expect(bridge.request.mock.calls.filter(([op]) => op === "createHyperObjective")).toEqual([]);
  expect(screen.getByText("HyperAgent is turned off")).toBeTruthy();
  await act(async () => { client.api.set("getHyperAgent", {}, { ...state, enabled: true, config_revision: 5 }); });
  expect(input.value).toBe("Check the delivery.");
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(bridge.request.mock.calls.filter(([op]) => op === "createHyperObjective")).toHaveLength(1));
});
