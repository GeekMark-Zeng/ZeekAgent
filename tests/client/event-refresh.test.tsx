// @vitest-environment jsdom
import { act, cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";
import { useClient } from "../../apps/studio/src/state/client-context";
import { useQuery } from "../../apps/studio/src/state/queries";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { BridgeEvent, ServiceEvent } from "../../packages/client-sdk/protocol";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  configureConnection: vi.fn(),
  subscribe: vi.fn(),
  desktopAvailable: () => true,
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

async function setup() {
  let deliver!: (event: BridgeEvent) => void;
  bridge.configureConnection.mockResolvedValue({
    mode: "managed",
    endpoint: "http://127.0.0.1:8765/",
  });
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { items: [] },
  });
  bridge.subscribe.mockImplementation((_scope, callback) => {
    deliver = callback;
    queueMicrotask(() =>
      callback({ type: "stream_state", state: "connected" }),
    );
    return () => {};
  });
  function Queries() {
    const { connected } = useClient();
    useQuery("listRunOperations", { path: { run_id: "current" } });
    useQuery("listRunOperations", { path: { run_id: "historical" } });
    useQuery("getSessionContext", { path: { session_id: "session" } });
    useQuery("listSessionContexts", {
      path: { session_id: "session" },
      query: { after_version: 5 },
    });
    useQuery("getInvocationContext", { path: { invocation_id: "child" } });
    return <span>{connected ? "ready" : "starting"}</span>;
  }
  render(
    <PreferencesProvider>
      <ClientProvider>
        <Queries />
      </ClientProvider>
    </PreferencesProvider>,
  );
  await screen.findByText("ready");
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "getSessionContext",
      expect.anything(),
    ),
  );
  bridge.request.mockClear();
  const emit = async (type: string, payload: Record<string, unknown>) => {
    act(() =>
      deliver({
        type: "stream_event",
        subscription_id: "global",
        cursor: "next",
        event: {
          event_id: crypto.randomUUID(),
          sequence: 1,
          timestamp: "",
          type,
          run_id: "current",
          session_id: "session",
          payload,
        } as ServiceEvent,
      }),
    );
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 350));
    });
  };
  return emit;
}

it("does not recreate immutable lists for repeated running heartbeats", async () => {
  const emit = await setup();
  await emit("run.status", { status: "running", version: 2 });
  bridge.request.mockClear();
  await emit("run.status", { status: "running", version: 3 });
  expect(
    bridge.request.mock.calls.some(
      ([op]) => op === "listRunOperations" || op === "getSessionContext",
    ),
  ).toBe(false);
});

it("refreshes tool receipts only for the changed run", async () => {
  const emit = await setup();
  await emit("tool.execution", { status: "succeeded", tool_name: "edit_file" });
  expect(bridge.request).toHaveBeenCalledWith(
    "listRunOperations",
    expect.objectContaining({ path: { run_id: "current" } }),
  );
  expect(
    bridge.request.mock.calls.some(
      ([op, options]) =>
        op === "listRunOperations" && options.path.run_id === "historical",
    ),
  ).toBe(false);
  expect(
    bridge.request.mock.calls.some(([op]) => op === "getSessionContext"),
  ).toBe(false);
});

it("refreshes the selected Agent context after a new model input is captured", async () => {
  const emit = await setup();
  await emit("context.changed", { context_id: "new-capture" });
  expect(bridge.request).toHaveBeenCalledWith("getInvocationContext", {
    path: { invocation_id: "child" },
  });
  expect(bridge.request).toHaveBeenCalledWith("listSessionContexts", {
    path: { session_id: "session" },
    query: { after_version: 5 },
  });
});
