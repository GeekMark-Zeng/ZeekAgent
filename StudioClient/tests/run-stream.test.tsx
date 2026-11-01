// @vitest-environment jsdom
import type { ReactNode } from "react";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { BridgeEvent } from "../src/bridge/protocol";
import { useRunStream } from "../src/state/use-run-stream";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), subscribe: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

it("announces an error pause once and ignores replayed status events", async () => {
  const context = clientContext();
  let onEvent!: (event: BridgeEvent) => void;
  bridge.subscribe.mockImplementation((_scope, callback) => {
    onEvent = callback;
    return () => {};
  });
  const reason =
    "The provider request timed out. Check connectivity and retry.";
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "run", status: "paused", version: 3, generation: 1, reason }
        : {
            run: { id: "run", status: "running", version: 2, generation: 1 },
            snapshot_version: 10,
            snapshot_cursor: "snapshot",
          },
  }));
  const { result } = renderHook(() => useRunStream("run"), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() => expect(result.current.loaded).toBe(true));
  const event: BridgeEvent = {
    type: "stream_event",
    subscription_id: "stream",
    cursor: "11",
    event: {
      event_id: "paused",
      sequence: 11,
      type: "run.status",
      timestamp: "",
      run_id: "run",
      generation: 1,
      payload: { status: "paused", version: 3, reason },
    },
  };
  act(() => {
    onEvent(event);
    onEvent(event);
  });
  await waitFor(() => expect(result.current.run.status).toBe("paused"));
  expect(context.notice).toHaveBeenCalledExactlyOnceWith(reason);
});

it("marks retained run status as disconnected when the client connection drops", async () => {
  let context = clientContext();
  let onEvent!: (event: BridgeEvent) => void;
  const unsubscribe = vi.fn();
  bridge.subscribe.mockImplementation((_scope, callback) => {
    onEvent = callback;
    return unsubscribe;
  });
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      run: { id: "run", status: "running", version: 2, generation: 1 },
      snapshot_version: 10,
      snapshot_cursor: "snapshot",
    },
  });
  const { result, rerender } = renderHook(() => useRunStream("run"), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() => expect(result.current.loaded).toBe(true));
  act(() =>
    onEvent({
      type: "stream_state",
      subscription_id: "subscription",
      state: "connected",
    }),
  );
  expect(result.current.streamState).toBe("connected");

  context = { ...context, connected: false };
  rerender();

  expect(result.current.streamState).toBe("disconnected");
  expect(result.current.run).toMatchObject({ status: "running", version: 2 });
  expect(unsubscribe).toHaveBeenCalledOnce();
});

it("loads authoritative runtime after a terminal event and ignores older snapshots", async () => {
  const context = clientContext();
  let onEvent!: (event: BridgeEvent) => void;
  bridge.subscribe.mockImplementation((_scope, callback) => {
    onEvent = callback;
    return () => {};
  });
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "run", status: "succeeded", version: 3, elapsed_ms: 87500 }
        : {
            run: {
              id: "run",
              status: "running",
              version: 2,
              generation: 1,
              elapsed_ms: 1000,
            },
            snapshot_version: 10,
            snapshot_cursor: "snapshot",
          },
  }));
  const { result } = renderHook(() => useRunStream("run"), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() => expect(result.current.loaded).toBe(true));
  act(() =>
    onEvent({
      type: "stream_event",
      subscription_id: "stream",
      cursor: "11",
      event: {
        event_id: "finished",
        sequence: 11,
        type: "run.finished",
        timestamp: "",
        run_id: "run",
        generation: 1,
        payload: { status: "succeeded", version: 3 },
      },
    }),
  );
  await waitFor(() => expect(result.current.run.elapsed_ms).toBe(87500));
  expect(result.current.run.status).toBe("succeeded");
});

it("refreshes cancelled invocations on resume without refreshing each running heartbeat", async () => {
  const context = clientContext();
  const previous = {
    id: "main",
    run_id: "run",
    generation: 1,
    status: "cancelled",
    version: 2,
  };
  const current = { ...previous, generation: 2, status: "running", version: 3 };
  const list = vi.spyOn(context.api, "list").mockResolvedValue([current]);
  let onEvent!: (event: BridgeEvent) => void;
  bridge.subscribe.mockImplementation((_scope, callback) => {
    onEvent = callback;
    return () => {};
  });
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "run", status: "running", version: 3, generation: 2 }
        : {
            run: { id: "run", status: "cancelled", version: 2, generation: 1 },
            invocations: [previous],
            snapshot_version: 10,
            snapshot_cursor: "snapshot",
          },
  }));
  const { result } = renderHook(() => useRunStream("run"), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() => expect(result.current.loaded).toBe(true));
  const event = (sequence: number): BridgeEvent => ({
    type: "stream_event",
    subscription_id: "stream",
    cursor: String(sequence),
    event: {
      event_id: `running-${sequence}`,
      sequence,
      type: "run.status",
      timestamp: "",
      run_id: "run",
      generation: 2,
      payload: { status: "running", version: 3 },
    },
  });
  act(() => onEvent(event(11)));
  await waitFor(() =>
    expect(result.current.invocations[0]).toMatchObject(current),
  );
  act(() => {
    onEvent(event(12));
    onEvent(event(12));
  });
  expect(list).toHaveBeenCalledExactlyOnceWith("listInvocations", {
    path: { run_id: "run" },
  });
});

it("refreshes a resumed invocation after execution reopens it", async () => {
  const context = clientContext();
  const previous = {
    id: "main",
    run_id: "run",
    generation: 1,
    status: "cancelled",
    version: 2,
  };
  const current = { ...previous, status: "running", version: 3 };
  const list = vi
    .spyOn(context.api, "list")
    .mockResolvedValueOnce([previous])
    .mockResolvedValue([current]);
  let onEvent!: (event: BridgeEvent) => void;
  bridge.subscribe.mockImplementation((_scope, callback) => {
    onEvent = callback;
    return () => {};
  });
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? { id: "run", status: "running", version: 3, generation: 1 }
        : {
            run: { id: "run", status: "cancelled", version: 2, generation: 1 },
            invocations: [previous],
            snapshot_version: 10,
            snapshot_cursor: "snapshot",
          },
  }));
  const { result } = renderHook(() => useRunStream("run"), {
    wrapper: ({ children }: { children: ReactNode }) => (
      <ClientTestContext value={context}>{children}</ClientTestContext>
    ),
  });
  await waitFor(() => expect(result.current.loaded).toBe(true));
  const event = (
    sequence: number,
    type: string,
    payload: Record<string, unknown>,
  ): BridgeEvent => ({
    type: "stream_event",
    subscription_id: "stream",
    cursor: String(sequence),
    event: {
      event_id: `event-${sequence}`,
      sequence,
      type,
      timestamp: "",
      run_id: "run",
      invocation_id: type === "attempt.started" ? "main" : undefined,
      generation: 1,
      payload,
    },
  });
  act(() =>
    onEvent(event(11, "run.status", { status: "running", version: 3 })),
  );
  await waitFor(() => expect(list).toHaveBeenCalledTimes(1));
  act(() =>
    onEvent(event(12, "attempt.started", { kind: "graph", status: "running" })),
  );
  await waitFor(() =>
    expect(result.current.invocations[0]).toMatchObject(current),
  );
  act(() =>
    onEvent(event(13, "run.status", { status: "running", version: 4 })),
  );
  expect(list).toHaveBeenCalledTimes(2);
});
