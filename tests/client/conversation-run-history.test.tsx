// @vitest-environment jsdom
import { cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useConversationRuns } from "../../apps/studio/src/features/conversation/use-conversation-runs";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("loads long history in session pages instead of a request for every turn", async () => {
  const messages = Array.from({ length: 240 }, (_, index) => ({
    turn_id: `turn-${index}`,
  }));
  const run = {
    id: "last",
    turn_id: "turn-239",
    version: 5,
    status: "running",
  };
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data: {
      items:
        operation === "listSessionRuns"
          ? options.query?.cursor
            ? [{ ...run, version: 4, status: "queued" }]
            : [
                {
                  id: "old",
                  turn_id: "turn-0",
                  status: "succeeded",
                  phases: [{ phase: "response" }],
                },
              ]
          : [],
      next_cursor:
        operation === "listSessionRuns" && !options.query?.cursor
          ? "next"
          : null,
      snapshot_cursor: "stable",
    },
  }));
  const context = clientContext();
  const { result } = renderHook(
    () => useConversationRuns(messages, run, "session"),
    {
      wrapper: ({ children }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  await waitFor(() => expect(result.current.ready).toBe(true));
  expect(result.current.runs.map((value) => value.id)).toEqual(["old", "last"]);
  expect(result.current.runs[0].phases).toEqual([{ phase: "response" }]);
  expect(result.current.runs[1].status).toBe("running");
  expect(bridge.request.mock.calls.map(([operation]) => operation)).toEqual([
    "listSessionRuns",
    "listSessionRuns",
  ]);
});

it("does not publish a partially loaded history when a later page fails", async () => {
  bridge.request.mockImplementation(async (_operation, options) => {
    if (options.query?.cursor) throw new Error("Connection interrupted");
    return {
      status: 200,
      headers: {},
      data: {
        items: [{ id: "partial", turn_id: "old" }],
        next_cursor: "next",
        snapshot_cursor: "stable",
      },
    };
  });
  const context = clientContext();
  const { result } = renderHook(
    () => useConversationRuns([{ turn_id: "old" }], {}, "session"),
    {
      wrapper: ({ children }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current.ready).toBe(false);
  expect(result.current.runs).toEqual([]);
});

it("ignores an old session response after switching sessions", async () => {
  let release!: (value: unknown) => void;
  bridge.request.mockImplementation(async (_operation, options) => {
    if (options.path.session_id === "first")
      return new Promise((resolve) => {
        release = resolve;
      });
    return {
      status: 200,
      headers: {},
      data: { items: [{ id: "second-run" }] },
    };
  });
  const context = clientContext();
  const { result, rerender } = renderHook(
    ({ id }) => useConversationRuns([{ turn_id: "turn" }], {}, id),
    {
      initialProps: { id: "first" },
      wrapper: ({ children }) => (
        <ClientTestContext value={context}>{children}</ClientTestContext>
      ),
    },
  );
  rerender({ id: "second" });
  await waitFor(() => expect(result.current.runs[0]?.id).toBe("second-run"));
  release({ status: 200, headers: {}, data: { items: [{ id: "first-run" }] } });
  await waitFor(() => expect(result.current.ready).toBe(true));
  expect(result.current.runs.map((run) => run.id)).toEqual(["second-run"]);
});
