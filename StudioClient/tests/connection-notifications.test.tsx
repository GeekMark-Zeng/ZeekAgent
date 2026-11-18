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
import { ClientProvider } from "../src/state/ClientProvider";
import { useClient } from "../src/state/client-context";
import { PreferencesProvider } from "../src/preferences";
import type { BridgeEvent } from "../src/bridge/protocol";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  configureConnection: vi.fn(),
  subscribe: vi.fn(),
  desktopAvailable: () => true,
}));
vi.mock("../src/bridge/channel-client", () => bridge);

let deliver: (event: BridgeEvent) => void;
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.configureConnection.mockResolvedValue({
    mode: "managed",
    endpoint: "http://127.0.0.1:8765/",
    data_dir: "C:/studio/core-dev",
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
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function Probe({
  onReconnect,
}: {
  onReconnect?: (attempt: Promise<void>) => void;
}) {
  const client = useClient();
  return (
    <>
      <div aria-label="Connection state">
        {client.connecting
          ? "connecting"
          : client.connected
            ? "connected"
            : "disconnected"}
      </div>
      <div aria-label="Connection error">{client.connectionError?.message}</div>
      <button
        onClick={() => {
          const attempt = client.connect("http://127.0.0.1:9000/", "external");
          onReconnect?.(attempt);
        }}
      >
        Reconnect
      </button>
      <div aria-label="Current task">
        {`${client.selectedSessionId}:${client.workspaceId}:${client.draftKey}`}
      </div>
      <button
        onClick={() => {
          client.selectSession("session");
          client.selectWorkspace("workspace");
        }}
      >
        Select task
      </button>
      <input aria-label="Draft" />
    </>
  );
}
function show(onReconnect?: (attempt: Promise<void>) => void) {
  return render(
    <PreferencesProvider>
      <ClientProvider>
        <Probe onReconnect={onReconnect} />
      </ClientProvider>
    </PreferencesProvider>,
  );
}
function emit(state: string) {
  act(() =>
    deliver({
      type: "stream_state",
      subscription_id: "global",
      state,
      error: {
        code: "connection_failed",
        message: "Connection refused.",
        retryable: true,
      },
    }),
  );
}

it("connects quietly without a success notification", async () => {
  show();
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  expect(screen.queryByRole("status")).toBeNull();
});

it("keeps the new service connected when the old health request fails late", async () => {
  let failHealth!: (error: Error) => void;
  bridge.request.mockImplementationOnce(
    () =>
      new Promise((_resolve, reject) => {
        failHealth = reject;
      }),
  );
  show();
  await waitFor(() => expect(bridge.request).toHaveBeenCalledTimes(1));
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  await act(async () => failHealth(new Error("Old service stopped")));
  expect(screen.getByLabelText("Connection state").textContent).toBe(
    "connected",
  );
  expect(screen.getByLabelText("Connection error").textContent).toBe("");
  expect(screen.queryByRole("status")).toBeNull();
});

it("settles a pending connection and ignores its stream after another reconnect", async () => {
  const attempts: Promise<void>[] = [];
  show((attempt) => attempts.push(attempt));
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  const stop = vi.fn();
  let stale!: typeof deliver;
  bridge.subscribe.mockImplementationOnce((_scope, callback) => {
    stale = callback;
    return stop;
  });
  const button = screen.getByRole("button", { name: "Reconnect" });
  fireEvent.click(button);
  await waitFor(() => expect(stale).toBeDefined());
  const settled = vi.fn();
  void attempts[0].then(settled);
  fireEvent.click(button);
  await act(async () => {
    await attempts[1];
  });
  expect(stop).toHaveBeenCalledTimes(1);
  expect(settled).toHaveBeenCalledTimes(1);
  act(() =>
    stale({
      type: "stream_state",
      subscription_id: "old",
      state: "reset_required",
    }),
  );
  expect(screen.getByLabelText("Connection state").textContent).toBe(
    "connected",
  );
  expect(screen.queryByRole("status")).toBeNull();
});

it.each(["configuration", "health"])(
  "notifies about an initial %s failure while retaining its diagnostic",
  async (stage) => {
    const error = new Error("Connection refused.");
    if (stage === "configuration")
      bridge.configureConnection.mockRejectedValue(error);
    else bridge.request.mockRejectedValue(error);
    show();
    expect((await screen.findByRole("status")).textContent).toBe(
      "Unable to connect to the service. Check the connection in Settings.",
    );
    expect(screen.getByLabelText("Connection error").textContent).toBe(
      error.message,
    );
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "disconnected",
    );
  },
);

it("notifies once per outage and clears the stored error after reconnecting", async () => {
  show();
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  emit("reconnecting");
  expect(screen.getByRole("status").textContent).toBe(
    "Service connection interrupted. Check the connection in Settings.",
  );
  fireEvent.click(screen.getByRole("button", { name: "Dismiss notification" }));
  emit("reconnecting");
  emit("failed");
  expect(screen.queryByRole("status")).toBeNull();
  emit("connected");
  expect(screen.getByLabelText("Connection error").textContent).toBe("");
  emit("reconnecting");
  expect(screen.getByRole("status").textContent).toContain(
    "Service connection interrupted.",
  );
  expect(bridge.configureConnection).toHaveBeenCalledTimes(1);
});

it("recovers an expired stream without losing the selected task or draft", async () => {
  show();
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: "Select task" }));
  fireEvent.change(screen.getByLabelText("Draft"), {
    target: { value: "Keep my draft" },
  });
  const task = screen.getByLabelText("Current task").textContent;
  emit("reset_required");
  await waitFor(() =>
    expect(bridge.configureConnection).toHaveBeenCalledTimes(2),
  );
  await waitFor(() =>
    expect(screen.getByLabelText("Connection state").textContent).toBe(
      "connected",
    ),
  );
  expect(screen.getByLabelText("Current task").textContent).toBe(task);
  expect((screen.getByLabelText("Draft") as HTMLInputElement).value).toBe(
    "Keep my draft",
  );
  expect(screen.getByLabelText("Connection error").textContent).toBe("");
  expect(screen.getAllByRole("status")).toHaveLength(1);
});
