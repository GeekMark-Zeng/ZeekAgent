// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ReactNode } from "react";
import App from "../../apps/studio/src/App";
import { TooltipLayer, TOOLTIP_DELAY_MS } from "../../apps/studio/src/TooltipLayer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../apps/studio/src/features/conversation/ConversationPage", () => ({
  ConversationPage: ({ heading }: { heading: ReactNode }) => <>{heading}<div>Session</div></>,
}));

beforeEach(() => {
  vi.stubGlobal("innerWidth", 1440);
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function show(
  context = clientContext({ connected: false, selectedSessionId: "" }),
) {
  const ui = () => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <App />
        <TooltipLayer />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(ui());
  return { context, refresh: () => view.rerender(ui()) };
}

it("keeps home and sidebar actions in the global header while navigation remains available", () => {
  const { context } = show();
  const header = within(screen.getByRole("banner"));
  const home = header.getByRole("button", { name: "ZeekAgent home" });
  const toggle = header.getByRole("button", {
    name: "Toggle session explorer",
  });
  const expandedArtwork = toggle.querySelector("svg")!.innerHTML;
  fireEvent.click(toggle);
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  expect(toggle.querySelector("svg")!.innerHTML).not.toBe(expandedArtwork);
  fireEvent.click(toggle);
  expect(screen.getByRole("complementary")).toBeTruthy();
  expect(toggle.getAttribute("aria-expanded")).toBe("true");
  expect(toggle.querySelector("svg")!.innerHTML).toBe(expandedArtwork);
  fireEvent.click(home);
  expect(context.navigate).toHaveBeenCalledWith("sessions");
  const navigation = within(
    screen.getByRole("navigation", { name: "Main navigation" }),
  );
  for (const name of [
    "Sessions",
    "Workflows",
    "Library",
    "Activity",
    "Settings",
  ])
    expect(navigation.getByRole("button", { name })).toBeTruthy();
});

it("opens search from the running shell and returns to the session when dismissed", async () => {
  const { context, refresh } = show();
  context.dialog = { operation: "searchMessages" };
  refresh();
  await act(() => vi.dynamicImportSettled());
  const search = await screen.findByRole("dialog", { name: "Search sessions" });
  expect(within(search).getByPlaceholderText("Search titles and messages\u2026")).toBe(document.activeElement);
  context.dialog = null;
  refresh();
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(screen.getByText("Session")).toBeTruthy();
});

it("keeps the bottom frame free of service status controls", () => {
  const { context, refresh } = show();
  expect(screen.queryByRole("contentinfo")).toBeNull();
  expect(screen.queryByRole("button", { name: "Local service" })).toBeNull();
  context.connected = true;
  refresh();
  expect(screen.queryByRole("button", { name: "Local service" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: /Explore ZeekAgent/ }),
  ).toBeNull();
  expect(screen.queryByText("CORE", { exact: true })).toBeNull();
  expect(screen.queryByText(/Your tasks stay local\./)).toBeNull();
  expect(
    screen.queryByText(/Closing Studio stops its built-in service\./),
  ).toBeNull();
});

it("does not offer the session tree in workspace navigation", () => {
  show();
  expect(screen.queryByRole("button", { name: "Session tree" })).toBeNull();
});

it("shows the full session title on hover with the workspace explorer collapsed", () => {
  vi.useFakeTimers();
  vi.stubGlobal("innerWidth", 560);
  const context = clientContext({ connected: false, selectedSessionId: "session" });
  const title = "Review the offline recovery run and reconcile the last snapshot";
  context.api.set("getSession", { path: { session_id: "session" } }, { id: "session", title });
  show(context);
  const heading = within(screen.getByRole("main")).getByText(title);
  fireEvent.pointerOver(heading);
  act(() => vi.advanceTimersByTime(TOOLTIP_DELAY_MS));
  expect(screen.getByRole("tooltip").textContent).toBe(title);
});

it("labels the sidebar workspace list as workspaces", () => {
  show();
  const explorer = within(screen.getByRole("complementary"));
  expect(explorer.getByText("Workspaces", { exact: true })).toBeTruthy();
});

it("omits the retired workspace filter and directory path", () => {
  const context = clientContext({
    connected: false,
    selectedSessionId: "",
    workspaceId: "project",
  });
  context.api.set(
    "listWorkspaces",
    {},
    {
      items: [{ id: "project", name: "Project", root_path: "C:/Project" }],
    },
  );
  show(context);
  const explorer = within(screen.getByRole("complementary"));
  expect(
    explorer.queryByRole("button", { name: "Workspace filter" }),
  ).toBeNull();
  expect(explorer.queryByText("C:/Project", { exact: true })).toBeNull();
});

it("places the icon-only folder action beside the workspace list title", () => {
  show();
  const explorer = within(screen.getByRole("complementary"));
  const row = explorer.getByText("Workspaces", { exact: true }).parentElement!;
  expect(
    within(row).getByRole("button", { name: "Open folder" }).textContent,
  ).toBe("");
  expect(row.textContent).toBe("Workspaces");
});

it("keeps search available without displaying its keyboard shortcut", () => {
  const { context } = show();
  const explorer = within(screen.getByRole("complementary"));
  const search = explorer.getByRole("button", { name: "Search sessions" });
  expect(search.textContent).toBe("");
  const header = within(screen.getByRole("banner"));
  const home = within(header.getByRole("button", { name: "ZeekAgent home" }));
  expect(home.getByText("ZeekAgent", { ignore: "title" })).toBeTruthy();
  expect(search.parentElement?.textContent).toBe("Sessions");
  fireEvent.click(search);
  expect(context.openAction).toHaveBeenLastCalledWith({
    operation: "searchMessages",
  });
  fireEvent.keyDown(window, { ctrlKey: true, key: "k" });
  expect(context.openAction).toHaveBeenCalledTimes(2);
});

it("marks the active navigation page and changes its icon artwork when selected", () => {
  const { context, refresh } = show();
  const navigation = within(
    screen.getByRole("navigation", { name: "Main navigation" }),
  );
  const sessions = navigation.getByRole("button", { name: "Sessions" });
  expect(sessions.getAttribute("aria-current")).toBe("page");
  const activeArtwork = sessions.querySelector("svg")!.innerHTML;
  context.page = "settings";
  refresh();
  expect(sessions.getAttribute("aria-current")).toBeNull();
  expect(sessions.querySelector("svg")!.innerHTML).not.toBe(activeArtwork);
  expect(
    navigation
      .getByRole("button", { name: "Settings" })
      .getAttribute("aria-current"),
  ).toBe("page");
  context.page = "skills";
  refresh();
  expect(
    navigation
      .getByRole("button", { name: "Library" })
      .getAttribute("aria-current"),
  ).toBe("page");
});
