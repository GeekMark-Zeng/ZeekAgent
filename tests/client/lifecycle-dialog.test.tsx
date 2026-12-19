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
import { request } from "../../packages/desktop-bridge/channel-client";
import { ServiceError } from "../../packages/client-sdk/protocol";
import { ClientTestContext, clientContext } from "./client-test-context";
vi.mock("../../packages/desktop-bridge/channel-client", async (load) => ({
  ...(await load<object>()),
  request: vi.fn(),
}));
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
const response = (data: unknown, status = 200) => ({
  status,
  headers: { etag: '"7"' },
  data,
});
function setup(operation: "deleteWorkspace" | "deleteSession") {
  const workspace = operation === "deleteWorkspace";
  const context = clientContext({
    workspaceId: "w1",
    dialog: {
      operation,
      options: {
        path: workspace ? { workspace_id: "w1" } : { session_id: "s1" },
      },
    },
  });
  vi.mocked(request).mockImplementation(async (op) =>
    response(
      op === "getSessionActivity"
        ? { session_id: "s1", can_delete: true, resources: [] }
        : op === "getJob"
          ? { id: "job1", kind: "session_delete", status: "queued" }
          : {
              id: workspace ? "w1" : "s1",
              name: "Project",
              title: "Session",
              version: 7,
              workspace_id: "w1",
            },
    ),
  );
  const mutation = vi.spyOn(context.api, "mutate");
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, mutation };
}

it("loads session identity and activity concurrently before confirming deletion", async () => {
  const context = clientContext({
    dialog: {
      operation: "deleteSession",
      options: { path: { session_id: "s1" } },
    },
  });
  let finish!: (value: unknown) => void;
  const read = vi.spyOn(context.api, "read").mockImplementation((operation) =>
    operation === "getSession"
      ? new Promise((resolve) => {
          finish = resolve;
        })
      : Promise.resolve({ session_id: "s1", can_delete: true, resources: [] }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ActionDialog />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(read.mock.calls.map(([operation]) => operation)).toEqual([
    "getSession",
    "getSessionActivity",
  ]);
  await act(async () =>
    finish({ id: "s1", title: "Finished task", version: 7 }),
  );
  expect(
    (
      (await screen.findByRole("button", {
        name: "Delete session",
      })) as HTMLButtonElement
    ).disabled,
  ).toBe(false);
});

it("deletes an already idle session without a stop request or another metadata fetch", async () => {
  const { context, mutation } = setup("deleteSession");
  mutation.mockResolvedValue(
    response({ job_id: "cleanup", status: "queued" }, 202),
  );
  const button = await screen.findByRole("button", { name: "Delete session" });
  fireEvent.click(button);
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(mutation.mock.calls.map(([operation]) => operation)).toEqual([
    "deleteSession",
  ]);
  expect(
    vi
      .mocked(request)
      .mock.calls.filter(([operation]) => operation === "getSession"),
  ).toHaveLength(1);
  expect(mutation.mock.calls[0][1]?.headers).toEqual({ "If-Match": '"7"' });
});

it("explains workspace cascade scope and accepts a bodyless 204 response", async () => {
  const { context, mutation } = setup("deleteWorkspace");
  mutation.mockResolvedValue(response(null, 204));
  expect(
    screen.getByText(/All sessions in this workspace will also be hidden/),
  ).toBeTruthy();
  const confirm = await screen.findByRole("button", {
    name: "Delete workspace",
  });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  await waitFor(() =>
    expect(mutation).toHaveBeenCalledWith(
      "deleteWorkspace",
      expect.objectContaining({
        path: { workspace_id: "w1" },
        headers: { "If-Match": '"7"' },
        requestId: expect.any(String),
      }),
    ),
  );
  expect(mutation.mock.calls[0][1]?.body).toBeUndefined();
  await waitFor(() => expect(context.selectWorkspace).toHaveBeenCalledWith(""));
  expect(context.selectSession).toHaveBeenCalledWith("");
  expect(context.closeDialog).toHaveBeenCalledOnce();
  expect(context.notice).toHaveBeenCalledWith(
    "Workspace deleted. The project folder was kept.",
  );
});

it("retries uncertain deletion with the original request identity and version", async () => {
  const { context, mutation } = setup("deleteSession");
  let deletions = 0;
  mutation.mockImplementation(async (operation) => {
    if (operation === "stopSession")
      return response({ can_delete: true, resources: [] }, 202);
    if (++deletions === 1)
      throw new ServiceError({
        code: "connection_failed",
        message: "Connection lost",
        retryable: true,
      });
    return response({ job_id: "job1", status: "queued" }, 202);
  });
  const confirm = await screen.findByRole("button", {
    name: "Delete session",
  });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  fireEvent.click(
    await screen.findByRole("button", { name: "Retry deletion" }),
  );
  await waitFor(() => expect(mutation).toHaveBeenCalledTimes(2));
  expect(mutation.mock.calls[1]).toEqual(mutation.mock.calls[0]);
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(context.notice).toHaveBeenCalledWith("Session deleted.");
  expect(screen.queryByText("Session cleanup")).toBeNull();
  expect(vi.mocked(request).mock.calls.some(([op]) => op === "getJob")).toBe(
    false,
  );
});

it("shows blocking resources and keeps the selected workspace on conflict", async () => {
  const { context, mutation } = setup("deleteWorkspace");
  mutation.mockRejectedValue(
    new ServiceError({
      code: "dependency_conflict",
      status: 409,
      message: "Finish active work first.",
      retryable: false,
      details: {
        service: {
          blocking_resources: [{ kind: "run", id: "r1", status: "running" }],
        },
      },
    }),
  );
  const confirm = await screen.findByRole("button", {
    name: "Delete workspace",
  });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  expect(await screen.findByText("r1")).toBeTruthy();
  expect(context.selectWorkspace).not.toHaveBeenCalled();
  expect(context.closeDialog).not.toHaveBeenCalled();
  expect(
    screen.getByRole("button", { name: "Refresh and review" }),
  ).toBeTruthy();
});

it("closes an already accepted deletion without starting or inspecting another cleanup job", async () => {
  const { context, mutation } = setup("deleteSession");
  mutation.mockImplementation(async (operation) => {
    if (operation === "stopSession")
      return response({ can_delete: true, resources: [] }, 202);
    throw new ServiceError({
      code: "dependency_conflict",
      status: 409,
      retryable: false,
      message: "Deletion already accepted.",
      details: { service: { job_id: "original-job" } },
    });
  });
  const confirm = await screen.findByRole("button", {
    name: "Delete session",
  });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  await waitFor(() => expect(context.closeDialog).toHaveBeenCalledOnce());
  expect(context.selectSession).toHaveBeenCalledWith("");
  expect(context.notice).toHaveBeenCalledWith("Session deleted.");
  expect(mutation).toHaveBeenCalledTimes(1);
  expect(vi.mocked(request).mock.calls.some(([op]) => op === "getJob")).toBe(
    false,
  );
});

it("groups duplicate blocker cards while retaining distinct reasons", async () => {
  const { mutation } = setup("deleteSession");
  mutation.mockRejectedValue(
    new ServiceError({
      code: "dependency_conflict",
      status: 409,
      message: "Finish active work first.",
      retryable: false,
      details: {
        service: {
          blocking_resources: [
            { kind: "agent_task", id: "task1", status: "active_lease" },
            { kind: "agent_task", id: "task1", status: "active_lease" },
            { kind: "agent_task", id: "task1", status: "running" },
          ],
        },
      },
    }),
  );
  const confirm = await screen.findByRole("button", {
    name: "Delete session",
  });
  await waitFor(() =>
    expect((confirm as HTMLButtonElement).disabled).toBe(false),
  );
  fireEvent.click(confirm);
  await screen.findByText("Work associated with this session");
  expect(screen.getAllByText("task1")).toHaveLength(1);
  expect(screen.getAllByText("Active file lease")).toHaveLength(1);
  expect(screen.getByText("Running")).toBeTruthy();
});
