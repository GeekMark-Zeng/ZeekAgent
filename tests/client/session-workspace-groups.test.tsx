// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SessionNavigation } from "../../apps/studio/src/features/conversation/SessionNavigation";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});
const workspaces = [
  { id: "zeek", name: "ZeekAgent", root_path: "C:/Projects/ZeekAgent" },
  { id: "coffee", name: "CoffeePI", root_path: "C:/Projects/CoffeePI" },
];
const sessions = [
  { id: "z1", title: "Fix tabs", workspace_id: "zeek" },
  {
    id: "c1",
    title: "Design editor",
    workspace_id: "coffee",
  },
  {
    id: "z2",
    title: "Review service",
    workspace_id: "zeek",
  },
  {
    id: "n1",
    title: "Quick question",
    workspace_id: null,
  },
];
function setup(
  rows = sessions,
  projects = workspaces,
  workspaceId = "",
  endpoint = "http://localhost:8765",
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    selectedSessionId: "z1",
    connected: false,
    workspaceId,
    endpoint,
  });
  context.api.set("listSessions", { query: {} }, { items: rows });
  const content = (archived: boolean) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <SessionNavigation workspaces={projects} archived={archived} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(content(false));
  return {
    ...context,
    showArchived: (archived = true) => view.rerender(content(archived)),
  };
}

it("groups interleaved sessions under workspace headings without row metadata", () => {
  setup();
  const zeek = screen.getByRole("group", { name: "ZeekAgent" });
  expect(within(zeek).getByRole("button", { name: "Fix tabs" })).toBeTruthy();
  expect(
    within(zeek).getByRole("button", { name: "Review service" }),
  ).toBeTruthy();
  expect(
    within(zeek).queryByRole("button", { name: "Design editor" }),
  ).toBeNull();
  const coffee = screen.getByRole("group", { name: "CoffeePI" });
  expect(
    within(coffee).getByRole("button", { name: "Design editor" }),
  ).toBeTruthy();
  expect(
    screen.queryByText(/builtin:|· build|· ultrabuild|· tester/),
  ).toBeNull();
  expect(
    screen.getAllByRole("heading", { level: 3 }).map((el) => el.textContent),
  ).toEqual(["ZeekAgent", "CoffeePI", "No workspace"]);
});

it("restores collapsed workspace IDs after remount while keeping service scopes independent", () => {
  setup();
  fireEvent.click(
    screen.getByRole("button", { name: "ZeekAgent", expanded: true }),
  );
  cleanup();
  const renamed = workspaces.map((row) => ({ ...row, name: "Same name" }));
  setup(sessions, renamed);
  expect(
    screen.getByRole("button", { name: "Same name ZeekAgent", expanded: false }),
  ).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Fix tabs" })).toBeNull();
  expect(screen.getByRole("button", { name: "Design editor" })).toBeTruthy();
  cleanup();
  setup(sessions, renamed, "", "http://another.example:8765");
  expect(screen.getByRole("button", { name: "Fix tabs" })).toBeTruthy();
  cleanup();
  setup();
  fireEvent.click(
    screen.getByRole("button", { name: "ZeekAgent", expanded: false }),
  );
  cleanup();
  setup();
  expect(screen.getByRole("button", { name: "Fix tabs" })).toBeTruthy();
});

it("distinguishes identical workspace names with the shortest useful directory suffix", () => {
  const projects = [
    { id: "zeek", name: "ZeekTest", root_path: "C:/Repos/ZeekTest" },
    { id: "wire", name: "ZeekTest", root_path: "C:\\Repos\\wire\\ZeekTest" },
    { id: "one", name: "project", root_path: "/data/alpha/work/project" },
    { id: "two", name: "project", root_path: "/data/beta/work/project" },
    { id: "coffee", name: "CoffeePI", root_path: "/data/CoffeePI" },
  ];
  setup(sessions, projects);
  for (const name of ["ZeekTest Repos", "ZeekTest wire", "project alpha/work", "project beta/work", "CoffeePI"])
    expect(screen.getByRole("button", { name, expanded: true })).toBeTruthy();
  const direct = screen.getByRole("group", { name: "ZeekTest Repos" });
  expect(within(direct).getByRole("button", { name: "Fix tabs" })).toBeTruthy();
});

it("limits sidebar directory checks while continuing past a slow workspace", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const projects = Array.from({ length: 35 }, (_, i) => ({ id: String(i).padStart(2, "0"), name: "Folder " + i }));
  const context = clientContext();
  context.api.set("listSessions", { query: {} }, { items: [] });
  vi.spyOn(context.api, "read").mockResolvedValue({ items: [] });
  let pending = 0, peak = 0;
  const ready = new Map<string, () => void>();
  vi.spyOn(context.api, "readFresh").mockImplementation((_op, options) => {
    const id = String(options?.path?.workspace_id);
    peak = Math.max(peak, ++pending);
    return new Promise(resolve => ready.set(id, () => {
      pending--;
      resolve({ status: id === "01" ? "missing" : "available" });
    }));
  });
  render(<PreferencesProvider><ClientTestContext value={context}>
    <SessionNavigation workspaces={projects} />
  </ClientTestContext></PreferencesProvider>);
  await waitFor(() => expect(ready.has("01")).toBe(true));
  expect(peak).toBeLessThanOrEqual(8);
  await act(async () => { ready.get("01")!(); });
  await waitFor(() => expect(ready.has("08")).toBe(true));
  const missing = within(screen.getByRole("group", { name: "Folder 1" }));
  expect(await missing.findByLabelText("Directory not found")).toBeTruthy();
  for (let i = 0; i < projects.length; i++) {
    const id = projects[i].id;
    if (id !== "01") await act(async () => { ready.get(id)!(); });
  }
  expect(ready.size).toBe(35);
  expect(peak).toBeLessThanOrEqual(8);
});

it("collapses one workspace across later session pages without changing the selected session", () => {
  const context = setup(sessions.slice(0, 2));
  const group = screen.getByRole("group", { name: "ZeekAgent" });
  const toggle = within(group).getByRole("button", {
    name: "ZeekAgent",
    expanded: true,
  });
  fireEvent.click(toggle);
  expect(toggle.getAttribute("aria-expanded")).toBe("false");
  act(() =>
    context.api.set("listSessions", { query: {} }, { items: sessions }),
  );
  expect(within(group).queryByRole("button", { name: "Fix tabs" })).toBeNull();
  expect(
    within(group).queryByRole("button", { name: "Review service" }),
  ).toBeNull();
  expect(screen.getByRole("button", { name: "Design editor" })).toBeTruthy();
  fireEvent.click(toggle);
  expect(
    within(group).getByRole("button", { name: "Fix tabs", current: "page" }),
  ).toBeTruthy();
  expect(
    within(group).getByRole("button", { name: "Review service" }),
  ).toBeTruthy();
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(context.selectWorkspace).not.toHaveBeenCalled();
});

it("does not claim an unfinished session is running without its run state", () => {
  const unfinished = { ...sessions[0], active_run_id: "paused-run" };
  setup([unfinished]);
  const session = screen.getByRole("button", { name: /Fix tabs/ });
  expect(within(session).queryByLabelText("Completed, unread")).toBeNull();
  expect(within(session).queryByLabelText("Running")).toBeNull();
});

it("moves every session of an archived workspace out of Active and into Archived", () => {
  const context = setup(
    sessions,
    workspaces.map((workspace) => ({
      ...workspace,
      archived: workspace.id === "zeek",
    })),
  );
  expect(screen.queryByRole("heading", { name: "ZeekAgent" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Fix tabs" })).toBeNull();
  expect(screen.getByRole("button", { name: "Design editor" })).toBeTruthy();
  context.showArchived();
  const project = screen.getByRole("group", { name: "ZeekAgent" });
  expect(
    within(project).getByRole("button", { name: "Fix tabs" }),
  ).toBeTruthy();
  expect(
    within(project).getByRole("button", { name: "Review service" }),
  ).toBeTruthy();
  expect(
    within(project).getByRole("button", { name: "Restore workspace" }),
  ).toBeTruthy();
  expect(
    within(project).queryByRole("button", { name: "Restore session" }),
  ).toBeNull();
  expect(screen.queryByRole("button", { name: "Design editor" })).toBeNull();
});

it("responds immediately to workspace archive and restore results while preserving individual session archives", () => {
  const rows = [
    ...sessions,
    {
      id: "z3",
      title: "Archived review",
      workspace_id: "zeek",

      archived: true,
    },
  ];
  const context = setup(rows);
  act(() =>
    context.api.set(
      "getWorkspace",
      { path: { workspace_id: "zeek" } },
      { ...workspaces[0], version: 2, archived: true },
    ),
  );
  expect(screen.queryByRole("button", { name: "Fix tabs" })).toBeNull();
  context.showArchived();
  expect(screen.getByRole("button", { name: "Fix tabs" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Archived review" })).toBeTruthy();
  act(() =>
    context.api.set(
      "getWorkspace",
      { path: { workspace_id: "zeek" } },
      { ...workspaces[0], version: 3, archived: false },
    ),
  );
  expect(screen.queryByRole("button", { name: "Fix tabs" })).toBeNull();
  expect(screen.getByRole("button", { name: "Archived review" })).toBeTruthy();
  context.showArchived(false);
  expect(screen.getByRole("button", { name: "Fix tabs" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Archived review" })).toBeNull();
});

it("applies the archive status of a workspace resolved outside the current workspace page", () => {
  const context = setup([
    {
      id: "other",
      title: "Older project task",
      workspace_id: "unlisted",
    },
  ]);
  act(() =>
    context.api.set(
      "getWorkspace",
      { path: { workspace_id: "unlisted" } },
      { id: "unlisted", name: "Older project", archived: true, version: 4 },
    ),
  );
  expect(
    screen.queryByRole("button", { name: "Older project task" }),
  ).toBeNull();
  context.showArchived();
  expect(
    screen.getByRole("button", { name: "Older project task" }),
  ).toBeTruthy();
});

it("keeps workspace-free sessions in their own group", () => {
  setup();
  const group = screen.getByRole("group", { name: "No workspace" });
  expect(
    within(group).getByRole("button", { name: "Quick question" }),
  ).toBeTruthy();
  expect(within(group).queryByRole("button", { name: "Fix tabs" })).toBeNull();
});

it("keeps every workspace group visible while a workspace is selected for the current task", () => {
  setup(sessions, workspaces, "zeek");
  expect(screen.getByRole("button", { name: "Fix tabs" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Design editor" })).toBeTruthy();
  expect(screen.getByRole("button", { name: "Quick question" })).toBeTruthy();
});

it("keeps active workspaces manageable before they have any conversations", () => {
  setup([]);
  for (const name of ["ZeekAgent", "CoffeePI"]) {
    const group = screen.getByRole("group", { name });
    expect(
      within(group).getByRole("button", { name: "New session in workspace" }),
    ).toBeTruthy();
    expect(
      within(group).getByRole("button", { name: "Archive workspace" }),
    ).toBeTruthy();
    expect(
      within(group).getByRole("button", { name: "More workspace actions" }),
    ).toBeTruthy();
  }
});

it("offers an icon-only folder action above the workspace list", () => {
  setup();
  expect(screen.queryByRole("textbox", { name: "Filter sessions" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Search sessions" })).toBeNull();
  expect(screen.getByRole("button", { name: "Open folder" }).textContent).toBe(
    "",
  );
});

it("opens a grouped session without replacing the current draft workspace", () => {
  const context = setup();
  expect(
    screen
      .getByRole("button", { name: "Fix tabs" })
      .getAttribute("aria-current"),
  ).toBe("page");
  fireEvent.click(screen.getByRole("button", { name: "Design editor" }));
  expect(context.selectSession).toHaveBeenCalledWith("c1");
  expect(context.selectWorkspace).not.toHaveBeenCalled();
});

it("merges later session pages into existing workspace groups", () => {
  const context = setup(sessions.slice(0, 2));
  act(() =>
    context.api.set("listSessions", { query: {} }, { items: sessions }),
  );
  expect(screen.getAllByRole("heading", { name: "ZeekAgent" })).toHaveLength(1);
  expect(
    within(screen.getByRole("group", { name: "ZeekAgent" })).getByRole(
      "button",
      { name: "Review service" },
    ),
  ).toBeTruthy();
});

it("resolves a workspace not present on the current workspace list page", () => {
  const context = setup([
    {
      id: "other",
      title: "Remote work",
      workspace_id: "unlisted",
    },
  ]);
  act(() =>
    context.api.set(
      "getWorkspace",
      { path: { workspace_id: "unlisted" } },
      {
        id: "unlisted",
        name: "Another project",
        root_path: "C:/Projects/Other",
      },
    ),
  );
  expect(
    within(screen.getByRole("group", { name: "Another project" })).getByRole(
      "button",
      { name: "Remote work" },
    ),
  ).toBeTruthy();
  expect(screen.queryByRole("heading", { name: "No workspace" })).toBeNull();
});
