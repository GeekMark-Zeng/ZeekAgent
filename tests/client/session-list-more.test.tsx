// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { SessionNavigation } from "../../apps/studio/src/features/conversation/SessionNavigation";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { useQuery } from "../../apps/studio/src/state/queries";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  request: vi.fn(),
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

const project = { id: "w", name: "Project" };
const pagination = /^(?:Load more\b|More workspaces & sessions$)/;
let edge: ((visible: boolean) => void) | undefined;

async function reachEnd() {
  await waitFor(() => expect(edge).toBeDefined());
  act(() => edge!(true));
}
const first = {
  listWorkspaces: { items: [project], snapshot_cursor: "folders", next_cursor: "w2" },
  listSessions: {
    items: [{ id: "a", title: "First", workspace_id: "w" }],
    snapshot_cursor: "chats",
    next_cursor: "s2",
  },
};

function Navigation() {
  const workspaces = useQuery("listWorkspaces");
  return <SessionNavigation workspaces={workspaces.rows} />;
}

function setup(refreshedFolders: unknown = first.listWorkspaces) {
  edge = undefined;
  vi.stubGlobal(
    "IntersectionObserver",
    class {
      constructor(private report: (entries: { isIntersecting: boolean }[]) => void) {}
      observe(element: Element) {
        if (element.parentElement?.classList.contains("session-list"))
          edge = (visible) => this.report([{ isIntersecting: visible }]);
      }
      disconnect() {
        edge = undefined;
      }
    },
  );
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  client.api.set("listWorkspaces", {}, first.listWorkspaces);
  client.api.set("listSessions", {}, first.listSessions);
  vi.mocked(request).mockImplementation(async (op, options) => {
    if (op === "getWorkspaceAvailability") return { data: { status: "available" } } as never;
    if (op === "listWorkspaces" && !options?.query?.cursor) return { data: refreshedFolders } as never;
    if (!options?.query?.cursor) return { data: first[op as keyof typeof first] } as never;
    if (op === "listWorkspaces")
      return {
        data: { items: [{ id: "x", name: "Other" }], snapshot_cursor: "folders", next_cursor: null },
      } as never;
    return {
      data: {
        items: [{ id: "b", title: "Second", workspace_id: "w" }],
        snapshot_cursor: "chats",
        next_cursor: "s3",
      },
    } as never;
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <Navigation />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return client;
}

it("waits for the bottom then advances both snapshots once without a paging button", async () => {
  setup();
  expect(screen.queryByRole("button", { name: pagination })).toBeNull();
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toHaveLength(0);
  await reachEnd();
  expect(await screen.findByText("Other")).toBeTruthy();
  expect(await screen.findByText("Second")).toBeTruthy();
  expect(screen.getByText("First")).toBeTruthy();
  expect(screen.queryByRole("button", { name: pagination })).toBeNull();
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toEqual([
    ["listWorkspaces", { query: { cursor: "w2", snapshot_cursor: "folders" } }],
    ["listSessions", { query: { cursor: "s2", snapshot_cursor: "chats" } }],
  ]);
});

it("does not overwrite a refreshed sidebar with an earlier pending page", async () => {
  const { api } = setup();
  await waitFor(() => expect(edge).toBeDefined());
  await act(async () => {
    edge!(true);
    api.set("listSessions", {}, { items: [{ id: "c", title: "New snapshot", workspace_id: "w" }] });
  });
  expect(screen.getByText("New snapshot")).toBeTruthy();
  expect(screen.queryByText("Second")).toBeNull();
  expect(screen.queryByRole("button", { name: pagination })).toBeNull();
});

it("refreshes only the expired directory, retaining the other directory's successful page", async () => {
  setup({ items: [project], snapshot_cursor: "fresh", next_cursor: null });
  await waitFor(() => expect(edge).toBeDefined());
  vi.mocked(request).mockRejectedValueOnce(
    new ServiceError({
      code: "snapshot_expired",
      status: 410,
      message: "Expired",
      retryable: true,
    }),
  );
  act(() => edge!(true));
  expect(await screen.findByText("Second")).toBeTruthy();
  expect(screen.getByText("Project")).toBeTruthy();
  expect(vi.mocked(request).mock.calls.filter(([op]) => op === "listWorkspaces")).toEqual([
    ["listWorkspaces", { query: { cursor: "w2", snapshot_cursor: "folders" } }],
    ["listWorkspaces", {}],
  ]);
});

it("does not repeat pending pages when the list bounces across the bottom", async () => {
  setup();
  await waitFor(() => expect(edge).toBeDefined());
  await act(async () => {
    edge!(true);
    edge!(false);
    edge!(true);
  });
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toHaveLength(2);
});

it("keeps previous groups in place when a later session belongs to an empty group", async () => {
  const { api } = setup();
  await waitFor(() => expect(edge).toBeDefined());
  const folders = [project, { id: "y", name: "Before" }, { id: "x", name: "Other" }];
  act(() => api.set("listWorkspaces", {}, { items: folders, snapshot_cursor: "folders", next_cursor: null }));
  vi.mocked(request).mockResolvedValueOnce({
    data: {
      items: [{ id: "b", title: "Second", workspace_id: "x" }],
      snapshot_cursor: "chats",
      next_cursor: null,
    },
  } as never);
  await reachEnd();
  expect(await screen.findByText("Second")).toBeTruthy();
  expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual(["Project", "Before", "Other"]);
});

it("does not recheck unchanged workspace directories after appending folders", async () => {
  const { api } = setup();
  await screen.findByText("First");
  const checks = vi.spyOn(api, "readFresh");
  act(() => api.set("listWorkspaces", {}, { items: [project, { id: "x", name: "Other" }] }));
  await screen.findByText("Other");
  expect(
    checks.mock.calls
      .filter(([op]) => op === "getWorkspaceAvailability")
      .map(([, o]) => o?.path?.workspace_id),
  ).toEqual(["x"]);
});

it("leaves an unsuccessful page available for an explicit retry without a request loop", async () => {
  setup();
  await waitFor(() => expect(edge).toBeDefined());
  vi.mocked(request).mockRejectedValueOnce(new Error("Offline"));
  act(() => edge!(true));
  const retry = await screen.findByRole("button", { name: "Retry" });
  expect(screen.getByText("Second")).toBeTruthy();
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toHaveLength(2);
  fireEvent.click(retry);
  expect(await screen.findByText("Other")).toBeTruthy();
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toHaveLength(3);
});

it("drops a failed page's retry when a refreshed directory has no further pages", async () => {
  const { api } = setup();
  await waitFor(() => expect(edge).toBeDefined());
  vi.mocked(request).mockRejectedValueOnce(new Error("Offline"));
  act(() => edge!(true));
  expect(await screen.findByRole("button", { name: "Retry" })).toBeTruthy();
  act(() =>
    api.set("listWorkspaces", {}, { items: [project], snapshot_cursor: "replacement", next_cursor: null }),
  );
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
});
