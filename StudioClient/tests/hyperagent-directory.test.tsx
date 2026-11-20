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
import { HyperAgentDirectory } from "../src/features/hyperagent/HyperAgentDirectory";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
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
