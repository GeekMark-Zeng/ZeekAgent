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
import { ClientProvider } from "../../apps/studio/src/state/ClientProvider";
import { SessionNavigation } from "../../apps/studio/src/features/conversation/SessionNavigation";
import { useClient } from "../../apps/studio/src/state/client-context";
import { useQuery } from "../../apps/studio/src/state/queries";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ServiceError, type BridgeEvent } from "../../packages/client-sdk/protocol";

const bridge = vi.hoisted(() => ({
  request: vi.fn(),
  configureConnection: vi.fn(),
  subscribe: vi.fn(),
  desktopAvailable: () => true,
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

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
      <div aria-label="Action">{client.dialog?.title}</div>
      <button
        onClick={() => {
          client.selectSession("session");
          client.selectWorkspace("workspace");
        }}
      >
        Select task
      </button>
      <button
        onClick={() =>
          client.openAction({ operation: "patchSession", title: "Edit task" })
        }
      >
        Edit task
      </button>
      <input aria-label="Draft" />
    </>
  );
}
function show(
  onReconnect?: (attempt: Promise<void>) => void,
  withNavigation = false,
) {
  return render(
    <PreferencesProvider>
      <ClientProvider>
        <Probe onReconnect={onReconnect} />
        {withNavigation && <SessionNavigation workspaces={[]} />}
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

it("shares one session list request between connection startup and the sidebar", async () => {
  let release!: () => void;
  const page = new Promise<void>((resolve) => {
    release = resolve;
  });
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "listSessions") await page;
    return { status: 200, headers: {}, data: { items: [] } };
  });
  show(undefined, true);
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([operation]) => operation === "listSessions",
      ),
    ).toBe(true),
  );
  await act(async () => release());
  await screen.findByText("connected");
  await screen.findByText("Your sessions will appear here.");
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "listSessions",
    ),
  ).toHaveLength(1);
});

it("keeps a healthy service usable while one startup catalog is slow or needs recovery", async () => {
  let fail!: (error: Error) => void;
  const catalog = new Promise((_resolve, reject) => { fail = reject; });
  bridge.request.mockImplementation(async operation => {
    if (operation === "listProviders") return catalog;
    return { status: 200, headers: {}, data: { items: [] } };
  });
  function ProviderStatus() {
    const providers = useQuery("listProviders", {}, false);
    return <div aria-label="Provider catalog error">{providers.error?.message}</div>;
  }
  render(<PreferencesProvider><ClientProvider><Probe /><ProviderStatus /></ClientProvider></PreferencesProvider>);
  await waitFor(() => expect(bridge.request.mock.calls.some(([op]) => op === "listProviders")).toBe(true));
  const waiting = screen.getByLabelText("Connection state").textContent;
  await act(async () => fail(new Error("Provider identity changed source roots.")));
  expect(screen.getByLabelText("Provider catalog error").textContent).toBe("Provider identity changed source roots.");
  expect(screen.getByLabelText("Connection state").textContent).toBe("connected");
  expect(waiting).toBe("connected");
  expect(screen.getByLabelText("Connection error").textContent).toBe("");
  expect(screen.queryByRole("status")).toBeNull();
});

it.each([
  ["managed", "C:/studio/another-profile"],
  ["external", null],
])(
  "clears the selected task and draft identity for another %s service at the same address",
  async (mode, data_dir) => {
    show();
    await screen.findByText("connected");
    fireEvent.click(screen.getByRole("button", { name: "Select task" }));
    fireEvent.click(screen.getByRole("button", { name: "Edit task" }));
    const previous = screen
      .getByLabelText("Current task")
      .textContent!.split(":")[2];
    bridge.configureConnection.mockResolvedValueOnce({
      mode,
      data_dir,
      endpoint: "http://127.0.0.1:8765/",
    });
    fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
    await waitFor(() => expect(bridge.subscribe).toHaveBeenCalledTimes(2));
    expect(screen.getByLabelText("Current task").textContent).toMatch(/^::.+/);
    expect(screen.getByLabelText("Current task").textContent).not.toBe(
      `::${previous}`,
    );
    expect(screen.getByLabelText("Action").textContent).toBe("");
  },
);

it("keeps the selected task for the same managed data directory on a new port", async () => {
  show();
  await screen.findByText("connected");
  fireEvent.click(screen.getByRole("button", { name: "Select task" }));
  const task = screen.getByLabelText("Current task").textContent;
  bridge.configureConnection.mockResolvedValueOnce({
    mode: "managed",
    endpoint: "http://127.0.0.1:9800/",
    data_dir: "C:/studio/core-dev",
  });
  fireEvent.click(screen.getByRole("button", { name: "Reconnect" }));
  await waitFor(() => expect(bridge.subscribe).toHaveBeenCalledTimes(2));
  expect(screen.getByLabelText("Current task").textContent).toBe(task);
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

it("explains where to find the offline migration help", async () => {
  const reason = "Review the local database before starting Studio.";
  const message = "Existing files were preserved.";
  bridge.configureConnection.mockRejectedValue(
    new ServiceError({
      code: "sidecar_database_incompatible",
      message,
      retryable: false,
      details: { migration_help_command: "& 'C:/Studio/zeekagent-migrate.exe' --help" },
    }),
  );
  show();
  expect((await screen.findByRole("status")).textContent).toBe(
    reason + " See Settings → General → Manage connection for the command.",
  );
  expect(screen.getByLabelText("Connection error").textContent).toBe(message);
});

it("explains legacy storage in a localized startup notification", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  bridge.configureConnection.mockRejectedValue(
    new ServiceError({
      code: "sidecar_database_incompatible",
      message: "Generic database error.",
      retryable: false,
      details: { database_state: "legacy", migration_help_command: "& 'C:/Studio/zeekagent-migrate.exe' --help" },
    }),
  );
  show();
  const notice = (await screen.findByRole("status")).textContent;
  expect(notice).toContain("\u79bb\u7ebf\u8fc1\u79fb");
  expect(notice).toContain("\u7ba1\u7406\u8fde\u63a5");
});

it("localizes the migration notice and settings path in Chinese", async () => {
  localStorage.setItem("zeek-studio-appearance", JSON.stringify({ language: "zh-CN" }));
  bridge.configureConnection.mockRejectedValue(
    new ServiceError({
      code: "sidecar_database_incompatible",
      message: "Close Studio before maintenance.",
      retryable: false,
      details: { migration_help_command: "& 'C:/Studio/zeekagent-migrate.exe' --help" },
    }),
  );
  show();
  const notice = (await screen.findByRole("status")).textContent;
  expect(notice).toContain("\u672c\u5730\u6570\u636e\u5e93");
  expect(notice).toContain("\u8bbe\u7f6e → \u5e38\u89c4 → \u7ba1\u7406\u8fde\u63a5");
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
