// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ActionDialog } from "../../apps/studio/src/features/shared/ActionDialog";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  ...bridge,
}));
const sessions = [
  {
    id: "s1",
    title: "Solar workshop",
    workspace_id: "w1",
    updated_at: "2026-10-25",
  },
  {
    id: "s2",
    title: "Night garden",
    workspace_id: "w2",
    updated_at: "2026-10-24",
  },
];
const hit = (id: string, snippet: string) => ({
  message: { id: `m-${id}`, session_id: id, role: "assistant" },
  snippet,
});
function show(workspaceId = "") {
  const context = clientContext({
    dialog: { operation: "searchMessages" },
    workspaceId,
  });
  context.api.set(
    "listWorkspaces",
    {},
    { items: [{ id: "w1", name: "ZeekTest" }] },
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <button>Search launcher</button>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data:
      operation === "listSessions"
        ? {
            items: options.query.cursor ? [sessions[1]] : [sessions[0]],
            next_cursor: options.query.cursor ? null : "titles-2",
            snapshot_cursor: "titles-snapshot",
          }
        : {
            items: [],
            next_cursor: null,
            snapshot_cursor: "messages-snapshot",
          },
  }));
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("replaces the generic message search form with an autofocus conversation search", async () => {
  show();
  const input = screen.getByRole("combobox", { name: "Search sessions" });
  expect(document.activeElement).toBe(input);
  expect(
    await screen.findByRole("option", { name: /Night garden/ }),
  ).toBeTruthy();
  expect(screen.queryByText("Filters")).toBeNull();
  expect(screen.queryByText("Cursor")).toBeNull();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "searchMessages",
    ),
  ).toHaveLength(0);
  expect(bridge.request).toHaveBeenCalledWith(
    "listSessions",
    expect.objectContaining({
      query: expect.objectContaining({
        cursor: "titles-2",
        snapshot_cursor: "titles-snapshot",
      }),
    }),
  );
});

it("merges title and content matches into unique conversations and opens the selected record", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "searchMessages"
      ? {
          status: 200,
          headers: {},
          data: {
            items: [
              hit("s2", "Solar powered garden"),
              hit("s2", "Solar backup"),
            ],
            next_cursor: null,
            snapshot_cursor: "messages-snapshot",
          },
        }
      : original(operation, options),
  );
  const context = show();
  const mutate = vi.spyOn(context.api, "mutate");
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "solar" },
  });
  expect(await screen.findByText("Solar powered garden")).toBeTruthy();
  expect(screen.getAllByRole("option")).toHaveLength(2);
  fireEvent.click(screen.getByRole("option", { name: /Night garden/ }));
  expect(context.selectSession).toHaveBeenCalledWith("s2");
  expect(context.closeDialog).toHaveBeenCalledOnce();
  expect(mutate).not.toHaveBeenCalled();
});

it("shows directory context for identically named workspaces before opening a search result", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (op, options) => {
    if (op === "getWorkspace" && options.path.workspace_id === "w2")
      return { status: 200, headers: {}, data: { id: "w2", name: "ZeekTest", root_path: "C:/wire/ZeekTest" } };
    return original(op, options);
  });
  const context = show();
  act(() => context.api.set("listWorkspaces", {}, { items: [
    { id: "w1", name: "ZeekTest", root_path: "C:/Repos/ZeekTest" },
  ] }));
  const target = await screen.findByRole("option", { name: /Night garden.*ZeekTest.*wire/ });
  expect(screen.getByRole("option", { name: /Solar workshop.*ZeekTest.*Repos/ })).toBeTruthy();
  fireEvent.click(target);
  expect(context.selectSession).toHaveBeenCalledWith("s2");
});

it("finds titles beyond the first session page even when no message matches", async () => {
  show();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "night" },
  });
  expect(
    await screen.findByRole("option", { name: /Night garden/ }),
  ).toBeTruthy();
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "searchMessages",
      ),
    ).toBe(true),
  );
  expect(screen.queryByRole("option", { name: /Solar workshop/ })).toBeNull();
});

it("ignores a late result after the query changes and cancels the old read", async () => {
  const original = bridge.request.getMockImplementation()!;
  let finish!: (value: unknown) => void;
  let previousSignal: AbortSignal | undefined;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation !== "searchMessages") return original(operation, options);
    if (options.query.query === "old") {
      previousSignal = options.signal;
      return new Promise((resolve) => {
        finish = resolve;
      });
    }
    return {
      status: 200,
      headers: {},
      data: {
        items: [hit("s2", "Current answer")],
        next_cursor: null,
        snapshot_cursor: "new",
      },
    };
  });
  show();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "old" } });
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "new" } });
  expect(await screen.findByText("Current answer")).toBeTruthy();
  finish({
    status: 200,
    headers: {},
    data: { items: [hit("s1", "Stale answer")], next_cursor: null },
  });
  await waitFor(() => expect(previousSignal?.aborted).toBe(true));
  expect(screen.queryByText("Stale answer")).toBeNull();
});

it("retains successful matches when pagination fails and retries the same snapshot", async () => {
  const original = bridge.request.getMockImplementation()!;
  let failed = false;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation !== "searchMessages") return original(operation, options);
    if (options.query.cursor && !failed) {
      failed = true;
      throw new Error("Search temporarily unavailable");
    }
    return {
      status: 200,
      headers: {},
      data: {
        items: [
          hit(
            options.query.cursor ? "s2" : "s1",
            options.query.cursor ? "Second match" : "First match",
          ),
        ],
        next_cursor: options.query.cursor ? null : "messages-2",
        snapshot_cursor: "messages-snapshot",
      },
    };
  });
  show();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "match" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("Search temporarily unavailable"),
  );
  expect(screen.getByText("First match")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByText("Second match")).toBeTruthy();
  expect(bridge.request).toHaveBeenCalledWith(
    "searchMessages",
    expect.objectContaining({
      query: expect.objectContaining({
        cursor: "messages-2",
        snapshot_cursor: "messages-snapshot",
      }),
    }),
  );
});

it("opens the highlighted conversation by keyboard and closes without a mutation", async () => {
  const context = show();
  await screen.findByRole("option", { name: /Night garden/ });
  fireEvent.keyDown(screen.getByRole("combobox"), { key: "ArrowDown" });
  fireEvent.keyDown(screen.getByRole("combobox"), { key: "Enter" });
  expect(context.selectSession).toHaveBeenCalledWith("s2");
  expect(context.closeDialog).toHaveBeenCalledOnce();
});

it("retains a content match resolved while the older title index is still loading", async () => {
  let finishIndex!: (value: unknown) => void;
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "listSessions")
      return new Promise((resolve) => {
        finishIndex = resolve;
      });
    if (operation === "getSession")
      return {
        status: 200,
        headers: {},
        data: { id: "s3", title: "Newly created task" },
      };
    return {
      status: 200,
      headers: {},
      data: {
        items: [hit("s3", "Current content")],
        next_cursor: null,
        snapshot_cursor: "newer",
      },
    };
  });
  show();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "current" },
  });
  expect(
    await screen.findByRole("option", { name: /Newly created task/ }),
  ).toBeTruthy();
  await act(async () =>
    finishIndex({
      status: 200,
      headers: {},
      data: { items: sessions, next_cursor: null, snapshot_cursor: "older" },
    }),
  );
  expect(
    screen.getByRole("option", { name: /Newly created task/ }),
  ).toBeTruthy();
});

it("reports a repeated search cursor without looping or discarding the successful page", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation(async (operation, options) =>
    operation === "searchMessages"
      ? {
          status: 200,
          headers: {},
          data: {
            items: [hit("s1", "Matching text")],
            next_cursor: "repeated",
            snapshot_cursor: "same",
          },
        }
      : original(operation, options),
  );
  show();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "matching" },
  });
  fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    expect.stringContaining("repeated a search cursor"),
  );
  expect(screen.getByText("Matching text")).toBeTruthy();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "searchMessages",
    ),
  ).toHaveLength(2);
});

it("cancels in-flight reads when the search closes and renders snippets as plain text", async () => {
  const original = bridge.request.getMockImplementation()!;
  let signal: AbortSignal | undefined;
  bridge.request.mockImplementation(async (operation, options) => {
    if (operation !== "searchMessages") return original(operation, options);
    signal = options.signal;
    return {
      status: 200,
      headers: {},
      data: {
        items: [hit("s1", '<script>alert("unsafe")</script>')],
        next_cursor: null,
        snapshot_cursor: "same",
      },
    };
  });
  show();
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "script" },
  });
  expect(
    await screen.findByText('<script>alert("unsafe")</script>'),
  ).toBeTruthy();
  expect(screen.getByRole("dialog").querySelector("script")).toBeNull();
  cleanup();
  expect(signal?.aborted).toBe(true);
});

it("reveals a matching conversation outside the current workspace filter when opening it", async () => {
  const context = show("w1");
  fireEvent.click(await screen.findByRole("option", { name: /Night garden/ }));
  expect(context.selectWorkspace).toHaveBeenCalledWith("w2");
  expect(context.selectSession).toHaveBeenCalledWith("s2");
});
