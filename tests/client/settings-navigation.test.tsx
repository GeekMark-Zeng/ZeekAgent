// @vitest-environment jsdom
import { useState } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import App from "../../apps/studio/src/App";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { translate } from "../../packages/design-system/i18n";
import type { Language } from "../../packages/client-core/settings/preferences-model";
import type { Page } from "../../apps/studio/src/state/client-context";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  ...bridge,
  desktopAvailable: () => false,
}));
vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: () => <div>Session</div>,
}));
const settings = {
  version: 1,
  limits: {
    subagents_per_run: 5,
    concurrent_model_requests: 10,
    tool_timeout_seconds: 120,
    event_retention_days: 7,
    checkpoints_per_thread: 100,
    database_backups: 5,
  },
  context: { automatic_compression: true },
  working_copies: { max_diff_lines: 1000 },
};
beforeEach(() => vi.stubGlobal("innerWidth", 1440));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

async function show(initialPage: Page = "settings", language: Language = "en") {
  if (!localStorage.getItem("zeek-studio-appearance"))
    localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language }));
  const context = clientContext({ connected: false });
  context.api.set("getServiceSettings", {}, settings);
  context.api.set(
    "listSessions",
    { query: {} },
    { items: [{ id: "s1", title: "Existing task" }] },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { ...settings, version: 2 },
  });
  function Harness() {
    const [page, navigate] = useState(initialPage);
    return (
      <PreferencesProvider>
        <ClientTestContext value={{ ...context, page, navigate }}>
          <App />
        </ClientTestContext>
      </PreferencesProvider>
    );
  }
  render(<Harness />);
  if (initialPage === "settings") {
    await act(() => vi.dynamicImportSettled());
    expect(screen.getByRole("tabpanel")).toBeTruthy();
  }
  return context;
}

it("replaces conversation controls with vertical settings navigation in the sidebar", async () => {
  await show();
  const sidebar = within(screen.getByRole("complementary"));
  const categories = sidebar.getByRole("tablist", {
    name: "Settings categories",
  });
  expect(categories.getAttribute("aria-orientation")).toBe("vertical");
  expect(within(categories).getAllByRole("tab")).toHaveLength(11);
  expect(
    sidebar.getByRole("searchbox", { name: "Search settings" }),
  ).toBeTruthy();
  expect(sidebar.queryByRole("button", { name: "New session" })).toBeNull();
  expect(sidebar.queryByRole("button", { name: "Existing task" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Toggle session explorer" }),
  ).toBeNull();
  expect(
    within(screen.getByRole("tabpanel", { name: "General" })).queryByRole(
      "tablist",
    ),
  ).toBeNull();
});

it("keeps settings expanded on narrow windows and retains the previous conversation collapse choice", async () => {
  localStorage.setItem("zeek-studio-explorer-width", "480");
  await show("sessions");
  fireEvent.click(
    screen.getByRole("button", { name: "Toggle session explorer" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Settings" }));
  act(() => {
    window.innerWidth = 560;
    window.dispatchEvent(new Event("resize"));
  });
  expect(screen.getByRole("complementary").hidden).toBe(false);
  expect(
    screen
      .getByRole("separator", { name: "Resize sidebar" })
      .getAttribute("aria-valuenow"),
  ).toBe("220");
  expect(screen.getByRole("tab", { name: "General" })).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Close session explorer" }),
  ).toBeNull();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(screen.getByRole("complementary").hidden).toBe(false);
  act(() => {
    window.innerWidth = 1440;
    window.dispatchEvent(new Event("resize"));
  });
  expect(
    screen
      .getByRole("separator", { name: "Resize sidebar" })
      .getAttribute("aria-valuenow"),
  ).toBe("480");
  fireEvent.click(screen.getByRole("button", { name: "Sessions" }));
  expect(
    screen
      .getByRole("button", { name: "Toggle session explorer" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
});

it("opens a newly selected category at the top after scrolling another category", async () => {
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  fireEvent.scroll(screen.getByRole("tabpanel", { name: "Execution" }), {
    target: { scrollTop: 800 },
  });
  fireEvent.click(screen.getByRole("tab", { name: "General" }));
  expect(screen.getByRole("tabpanel", { name: "General" }).scrollTop).toBe(0);
});

it.each<Language>(["en", "zh-CN"])(
  "finds setting content across languages in the %s interface",
  async (language) => {
    await show("settings", language);
    const label = (value: string) => translate(value, language);
    const query =
      language === "en"
        ? translate("Automatic compression", "zh-CN")
        : "automatic compression";
    fireEvent.change(
      screen.getByRole("searchbox", { name: label("Search settings") }),
      { target: { value: query } },
    );
    expect(screen.getAllByRole("tab")).toHaveLength(1);
    fireEvent.click(screen.getByRole("tab", { name: label("Execution") }));
    expect(
      screen.getByRole("switch", { name: label("Automatic compression") }),
    ).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: label("Clear settings search") }),
    );
    expect(screen.getAllByRole("tab")).toHaveLength(11);
    expect(bridge.request).not.toHaveBeenCalled();
  },
);

it("reveals matching advanced settings without losing an unsaved service draft", async () => {
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  fireEvent.change(
    screen.getByRole("spinbutton", { name: "Tool timeout seconds" }),
    { target: { value: "150" } },
  );
  fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), {
    target: { value: "maximum diff lines" },
  });
  fireEvent.click(screen.getByRole("tab", { name: "Execution" }));
  expect(
    screen.getByRole("spinbutton", { name: "Maximum diff lines" }),
  ).toBeTruthy();
  expect(
    (
      screen.getByRole("spinbutton", {
        name: "Tool timeout seconds",
      }) as HTMLInputElement
    ).value,
  ).toBe("150");
  fireEvent.click(
    screen.getByRole("button", { name: "Clear settings search" }),
  );
  fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("patchServiceSettings", {
      headers: { "If-Match": '"1"' },
      body: { limits: { ...settings.limits, tool_timeout_seconds: 150 } },
    }),
  );
});

it("supports empty search, keyboard navigation and the settings search shortcut", async () => {
  const context = await show();
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  const input = screen.getByRole("searchbox", { name: "Search settings" });
  expect(document.activeElement).toBe(input);
  expect(context.openAction).not.toHaveBeenCalled();
  fireEvent.change(input, { target: { value: "no-such-setting-9284" } });
  expect(screen.queryAllByRole("tab")).toHaveLength(0);
  expect(
    screen.getByText("No matching settings. Try another keyword."),
  ).toBeTruthy();
  fireEvent.keyDown(input, { key: "Escape" });
  const general = screen.getByRole("tab", { name: "General" });
  fireEvent.keyDown(general, { key: "ArrowDown" });
  const appearance = screen.getByRole("tab", { name: "Appearance" });
  expect(document.activeElement).toBe(appearance);
  fireEvent.keyDown(appearance, { key: "ArrowDown" });
  expect(document.activeElement).toBe(
    screen.getByRole("tab", { name: "Workspace" }),
  );
  expect(screen.getByRole("tabpanel", { name: "Workspace" })).toBeTruthy();
});

function systemAppearance(dark: boolean) {
  const listeners = new Set<(event: MediaQueryListEvent) => void>();
  const media = {
    matches: dark,
    media: "(prefers-color-scheme: dark)",
    addEventListener: (
      _name: string,
      listener: (event: MediaQueryListEvent) => void,
    ) => listeners.add(listener),
    removeEventListener: (
      _name: string,
      listener: (event: MediaQueryListEvent) => void,
    ) => listeners.delete(listener),
  };
  vi.stubGlobal("matchMedia", () => media);
  return (next: boolean) =>
    act(() => {
      media.matches = next;
      listeners.forEach((listener) =>
        listener({ matches: next } as MediaQueryListEvent),
      );
    });
}

it("defaults to system appearance and follows live operating system changes", async () => {
  const changeSystem = systemAppearance(false);
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  expect(
    screen
      .getByRole("radio", { name: "Follow system" })
      .getAttribute("aria-checked"),
  ).toBe("true");
  expect(document.documentElement.dataset.theme).toBe("light");
  expect(localStorage.getItem("zeek-studio-theme")).toBe("system");
  changeSystem(true);
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(
    screen
      .getByRole("radio", { name: "Follow system" })
      .getAttribute("aria-checked"),
  ).toBe("true");
});

it("keeps a saved manual appearance until the user chooses to follow the system", async () => {
  const changeSystem = systemAppearance(true);
  localStorage.setItem("zeek-studio-theme", "light");
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  expect(
    screen.getByRole("radio", { name: "Light" }).getAttribute("aria-checked"),
  ).toBe("true");
  changeSystem(false);
  changeSystem(true);
  expect(document.documentElement.dataset.theme).toBe("light");
  fireEvent.click(screen.getByRole("radio", { name: "Follow system" }));
  expect(document.documentElement.dataset.theme).toBe("dark");
  expect(localStorage.getItem("zeek-studio-theme")).toBe("system");
});

it("keeps appearance in a searchable settings page without duplicate rail or General controls", async () => {
  await show();
  const main = within(screen.getByRole("navigation", { name: "Main navigation" }));
  expect(main.queryByRole("button", { name: /^Switch to/ })).toBeNull();
  expect(screen.queryByRole("button", { name: "Interface language" })).toBeNull();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: translate("Mocha Brown", "zh-CN") } });
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  const panel = within(screen.getByRole("tabpanel", { name: "Appearance" }));
  expect(panel.getByRole("button", { name: "Interface language" })).toBeTruthy();
  expect(panel.queryByRole("button", { name: "Save changes" })).toBeNull();
});

it("remembers a palette per system mode after reopening Studio", async () => {
  const changeSystem = systemAppearance(true);
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  fireEvent.click(screen.getByRole("radio", { name: "Iris Purple" }));
  expect(document.documentElement.dataset.palette).toBe("iris");
  changeSystem(false);
  expect(document.documentElement.dataset.palette).toBe("studio");
  fireEvent.click(screen.getByRole("radio", { name: "Mocha Brown" }));
  cleanup();
  await show();
  expect(document.documentElement.dataset.palette).toBe("mocha");
  changeSystem(true);
  expect(document.documentElement.dataset.palette).toBe("iris");
  expect(bridge.request).not.toHaveBeenCalled();
});

it("moves the selected palette and keyboard focus together", async () => {
  await show();
  fireEvent.click(screen.getByRole("tab", { name: "Appearance" }));
  fireEvent.keyDown(screen.getByRole("radio", { name: "Studio Blue" }), { key: "ArrowRight" });
  const gray = screen.getByRole("radio", { name: "Graphite Gray" });
  expect(document.activeElement).toBe(gray);
  expect(gray.getAttribute("aria-checked")).toBe("true");
  expect(document.documentElement.dataset.palette).toBe("graphite");
  fireEvent.keyDown(gray, { key: "Home" });
  expect(document.documentElement.dataset.palette).toBe("studio");
});
