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
import { ResourceDeleteDialog } from "../../apps/studio/src/features/workspaces/ResourceDeleteDialog";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

beforeEach(() =>
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  ),
);
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  localStorage.clear();
});

function setup(unknown = false) {
  const context = clientContext({
    dialog: {
      operation: "deleteSession",
      options: { path: { session_id: "s1" } },
    },
  });
  const paused = {
    session_id: "s1",
    can_delete: false,
    resources: [
      { kind: "run", id: "paused-run", status: "paused" },
      { kind: "development", id: "unfinished-task", status: "paused" },
    ],
  };
  const stopped = unknown
    ? {
        ...paused,
        resources: [
          { kind: "operation", id: "unknown-effect", status: "unknown" },
        ],
      }
    : { session_id: "s1", can_delete: true, resources: [] };
  vi.spyOn(context.api, "read").mockImplementation(async (operation) =>
    operation === "getSessionActivity"
      ? paused
      : { id: "s1", title: "Game", version: 7 },
  );
  const mutate = vi
    .spyOn(context.api, "mutate")
    .mockImplementation(async (operation) => ({
      status: 202,
      headers: {},
      data: operation === "stopSession" ? stopped : { job_id: "cleanup" },
    }));
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ResourceDeleteDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  const reconnect = (connected: boolean) =>
    view.rerender(
      <PreferencesProvider>
        <ClientTestContext value={{ ...context, connected }}>
          <ResourceDeleteDialog />
        </ClientTestContext>
      </PreferencesProvider>,
    );
  return { context, mutate, reconnect };
}

it("does not delete a session after receiving a stop result from a previous connection", async () => {
  const { context, mutate } = setup();
  let finish!: () => void;
  mutate.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = () =>
          resolve({
            status: 200,
            headers: {},
            data: { can_delete: true, resources: [] },
          });
      }),
  );
  await screen.findByText("paused-run");
  fireEvent.click(
    screen.getByRole("button", { name: "Stop and delete session" }),
  );
  await act(async () => {
    context.api.clear();
    finish();
  });
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "stopSession",
  ]);
});

it("shows paused resumable work before confirmation and stops it before deletion", async () => {
  const { context, mutate } = setup();
  expect(await screen.findByText("paused-run")).toBeTruthy();
  expect(screen.getAllByText("Paused (resumable)")).toHaveLength(2);
  const button = await screen.findByRole("button", {
    name: "Stop and delete session",
  });
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "stopSession",
    "deleteSession",
  ]);
  expect(mutate.mock.calls[0][1]?.body).toEqual({ expected_version: 7 });
});

it("keeps the session and a usable retry action when an operation is unknown", async () => {
  const { context, mutate } = setup(true);
  const button = await screen.findByRole("button", {
    name: "Stop and delete session",
  });
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  expect(await screen.findByText("unknown-effect")).toBeTruthy();
  await waitFor(() =>
    expect(
      screen
        .getByRole("button", { name: "Stop and delete session" })
        .hasAttribute("disabled"),
    ).toBe(false),
  );
  expect(mutate.mock.calls.map(([operation]) => operation)).toEqual([
    "stopSession",
  ]);
  expect(context.selectSession).not.toHaveBeenCalled();
  expect(context.closeDialog).not.toHaveBeenCalled();
});

it("shows the stopping phase immediately and sends only one request for repeated clicks", async () => {
  const { mutate } = setup();
  mutate.mockImplementation(() => new Promise(() => {}));
  const button = await screen.findByRole("button", {
    name: "Stop and delete session",
  });
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  expect(screen.getByRole("status").textContent).toContain(
    "Stopping session work",
  );
  fireEvent.click(button);
  expect(mutate).toHaveBeenCalledTimes(1);
});

it("keeps the stop request identity after disconnecting and reconnecting to the same service", async () => {
  const { context, mutate, reconnect } = setup();
  let stopped = false;
  mutate.mockImplementation(async (operation) => {
    if (operation === "stopSession" && !stopped) {
      stopped = true;
      throw new ServiceError({
        code: "connection_failed",
        message: "Connection lost",
        retryable: true,
      });
    }
    return {
      status: 202,
      headers: {},
      data:
        operation === "stopSession"
          ? { can_delete: true, resources: [] }
          : { job_id: "cleanup" },
    };
  });
  const button = await screen.findByRole("button", {
    name: "Stop and delete session",
  });
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  await screen.findByRole("alert");
  reconnect(false);
  reconnect(true);
  await waitFor(() =>
    expect((button as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(button);
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(mutate.mock.calls[1]).toEqual(mutate.mock.calls[0]);
});
