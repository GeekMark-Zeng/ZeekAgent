// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { request } from "../src/bridge/channel-client";
import { ServiceError } from "../src/bridge/protocol";
import { SessionNavigation } from "../src/features/conversation/SessionNavigation";
import { PreferencesProvider } from "../src/preferences";
import { useQuery } from "../src/state/queries";
import { ClientTestContext, clientContext } from "./client-test-context";

vi.mock("../src/bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  request: vi.fn(),
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const project = { id: "w", name: "Project" };
const pagination = /^(?:Load more\b|More workspaces & sessions$)/;
const first = {
  listWorkspaces: { items: [project], snapshot_cursor: "folders", next_cursor: "w2" },
  listSessions: { items: [{ id: "a", title: "First", workspace_id: "w" }], snapshot_cursor: "chats", next_cursor: "s2" },
};

function Navigation() {
  const workspaces = useQuery("listWorkspaces");
  return <SessionNavigation workspaces={workspaces.rows} />;
}

function setup() {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "en" }));
  const client = clientContext();
  client.api.set("listWorkspaces", {}, first.listWorkspaces);
  client.api.set("listSessions", {}, first.listSessions);
  vi.mocked(request).mockImplementation(async (op, options) => {
    if (op === "getWorkspaceAvailability") return { data: { status: "available" } } as never;
    if (!options?.query?.cursor) return { data: first[op as keyof typeof first] } as never;
    if (op === "listWorkspaces")
      return { data: { items: [{ id: "x", name: "Other" }], snapshot_cursor: "folders", next_cursor: null } } as never;
    return { data: { items: [{ id: "b", title: "Second", workspace_id: "w" }],
      snapshot_cursor: "chats", next_cursor: "s3" } } as never;
  });
  render(<PreferencesProvider><ClientTestContext value={client}>
    <Navigation />
  </ClientTestContext></PreferencesProvider>);
  return client;
}

it("uses one labeled footer to append one page per directory with independent cursors", async () => {
  setup();
  const more = await screen.findByRole("button", { name: "More workspaces & sessions" });
  await waitFor(() => expect(more.hasAttribute("disabled")).toBe(false));
  expect(screen.getAllByRole("button", { name: pagination })).toEqual([more]);
  fireEvent.click(more);
  expect(await screen.findByText("Other")).toBeTruthy();
  expect(await screen.findByText("Second")).toBeTruthy();
  expect(screen.getByText("First")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Load more sessions" })).toBeTruthy();
  expect(vi.mocked(request).mock.calls.filter(([, o]) => o?.query?.cursor)).toEqual([
    ["listWorkspaces", { query: { cursor: "w2", snapshot_cursor: "folders" } }],
    ["listSessions", { query: { cursor: "s2", snapshot_cursor: "chats" } }],
  ]);
});

it("does not overwrite a refreshed sidebar with an earlier pending page", async () => {
  const { api } = setup();
  const more = await screen.findByRole("button", { name: "More workspaces & sessions" });
  await waitFor(() => expect(more.hasAttribute("disabled")).toBe(false));
  await act(async () => {
    fireEvent.click(more);
    api.set("listSessions", {}, { items: [{ id: "c", title: "New snapshot", workspace_id: "w" }] });
  });
  expect(screen.getByText("New snapshot")).toBeTruthy();
  expect(screen.queryByText("Second")).toBeNull();
  expect(screen.queryByRole("button", { name: pagination })).toBeNull();
});

it("refreshes only the expired directory, retaining the other directory's successful page", async () => {
  setup();
  const more = await screen.findByRole("button", { name: "More workspaces & sessions" });
  await waitFor(() => expect(more.hasAttribute("disabled")).toBe(false));
  vi.mocked(request).mockRejectedValueOnce(new ServiceError({
    code: "snapshot_expired", status: 410, message: "Expired", retryable: true,
  }));
  fireEvent.click(more);
  expect(await screen.findByText("Second")).toBeTruthy();
  await waitFor(() => expect(more.hasAttribute("disabled")).toBe(false));
  expect(vi.mocked(request).mock.calls.filter(([op]) => op === "listWorkspaces")).toEqual([
    ["listWorkspaces", { query: { cursor: "w2", snapshot_cursor: "folders" } }],
    ["listWorkspaces", {}],
  ]);
});
