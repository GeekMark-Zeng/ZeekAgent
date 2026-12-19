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
import { HyperAgentDirectory } from "../../apps/studio/src/features/hyperagent/HyperAgentDirectory";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("browses globally, advances one page, and only changes the session on explicit navigation", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({
    workspaceId: "unrelated",
    selectedSessionId: "previous",
  });
  const alpha = {
    id: "w1",
    version: 1,
    name: "Project",
    root_path: "/main/project",
  };
  const beta = { ...alpha, id: "w2", root_path: "/lab/project" };
  bridge.request.mockImplementation(async (op, options) => {
    let data;
    if (op === "listHyperWorkspaces") {
      data = options.query.cursor
        ? { items: [beta], next_cursor: null }
        : { items: [alpha], next_cursor: "workspace-page-2" };
    } else if (op === "listHyperAgents") {
      data = {
        items: [
          {
            session_id: "s2",
            workspace_id: "w2",
            workspace_name: "Project",
            session_title: "Check refunds",
            run_id: null,
            run_status: null,
          },
        ],
        next_cursor: null,
      };
    } else throw new Error("The directory may only read summaries");
    return { status: 200, headers: {}, data };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentDirectory />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await screen.findByText("/main/project");
  expect(
    bridge.request.mock.calls.find(([op]) => op === "listHyperAgents")?.[1]
      .query.workspace_id,
  ).toBeUndefined();
  const projects = screen.getByRole("region", { name: "Workspaces" });
  fireEvent.click(within(projects).getByRole("button", { name: "Next page" }));
  fireEvent.click(await screen.findByText("/lab/project"));
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([op, opt]) =>
          op === "listHyperAgents" && opt.query.workspace_id === "w2",
      ),
    ).toBe(true),
  );
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(context.selectWorkspace).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: /Check refunds/ }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("w2");
  expect(context.selectSession).toHaveBeenCalledWith("s2");
});

it("shows recent results only for the selected workspace after switching between same-named directories", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const context = clientContext();
  const workspaces = ["main", "lab"].map(id => ({ id, name: "Project", root_path: "/" + id, version: 1 }));
  bridge.request.mockImplementation(async (operation, options) => {
    let items;
    if (operation === "listHyperWorkspaces") items = workspaces;
    else if (operation === "listHyperAgents") {
      const workspace = options.query.workspace_id || "all";
      items = [{ session_id: workspace, workspace_id: workspace, session_title: workspace + " session" }];
    } else if (operation === "listHyperWorkspaceActivity") {
      const id = options.path.workspace_id;
      items = [{ id, kind: "report", summary: id + " handover", occurred_at: "2026-11-24T08:00:00Z" }];
    } else throw Error("Unexpected directory request " + operation);
    return { status: 200, headers: {}, data: { items, next_cursor: null } };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <HyperAgentDirectory />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  fireEvent.click(await screen.findByText("/main"));
  const details = within(screen.getByRole("region", { name: "Workspace agents" }));
  fireEvent.click(await details.findByRole("button", { name: "Recent workspace results" }));
  await details.findByText("main handover");
  fireEvent.click(screen.getByText("/lab"));
  await details.findByRole("button", { name: /lab session/ });
  expect(details.queryByText("main handover")).toBeNull();
  const recent = details.getByRole("button", { name: "Recent workspace results" });
  expect(recent.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(recent);
  await details.findByText("lab handover");
  fireEvent.click(screen.getByRole("button", { name: "All workspaces" }));
  await details.findByRole("button", { name: /all session/ });
  expect(details.queryByText("lab handover")).toBeNull();
  expect(details.queryByRole("button", { name: "Recent workspace results" })).toBeNull();
});

it("starts at the first page after a new connection to the same endpoint", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const seen: Array<string | undefined> = [];
  bridge.request.mockImplementation(async (operation, options) => {
    const cursor = options.query?.cursor;
    if (operation === "listHyperWorkspaces") seen.push(cursor);
    return {
      status: 200,
      headers: {},
      data: {
        items: [],
        next_cursor:
          operation === "listHyperWorkspaces" && !cursor
            ? "only-valid-on-the-old-database"
            : null,
      },
    };
  });
  const directory = () => (
    <PreferencesProvider>
      <ClientTestContext value={{ ...context }}>
        <HyperAgentDirectory />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(directory());
  fireEvent.click(await screen.findByRole("button", { name: "Next page" }));
  await screen.findByRole("button", { name: "Previous page" });
  expect(seen).toEqual([undefined, "only-valid-on-the-old-database"]);
  act(() => context.api.clear());
  view.rerender(directory());
  await waitFor(() =>
    expect(seen).toEqual([
      undefined,
      "only-valid-on-the-old-database",
      undefined,
    ]),
  );
});
