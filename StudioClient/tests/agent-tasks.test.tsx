// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AgentTasks } from "../src/features/conversation/AgentTasks";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../src/state/records";
import { ServiceError } from "../src/bridge/protocol";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

const task: RecordValue = {
  id: "task-1",
  development_id: "dev-1",
  run_id: "run-2",
  revision: 3,
  generation: 2,
  status: "running",
  invocation_id: "inv-1",
  pending_message_count: 0,
  contract: {
    agent: "developer",
    task: "Build controls",
    writable_paths: ["src/controls.ts"],
    depends_on: ["task-0"],
    acceptance_criteria: ["Keyboard works"],
  },
};
function setup(tasks = [task], overrides: RecordValue = {}) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  context.api.set(
    "listAgentTaskMessages",
    { path: { task_id: "task-1" } },
    { items: [] },
  );
  const mutate = vi.spyOn(context.api, "mutate").mockResolvedValue({
    status: 200,
    headers: {},
    data: { id: "message-1", delivered: false },
  });
  const open = vi.fn();
  const view = (rows: RecordValue[]) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <AgentTasks
          tasks={rows}
          run={{
            id: "run-2",
            status: "running",
            development_id: "dev-1",
            ...overrides,
          }}
          onOpenOutput={open}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const rendered = render(view(tasks));
  return {
    context,
    mutate,
    open,
    rerender: (rows: RecordValue[]) => rendered.rerender(view(rows)),
  };
}
async function expand() {
  fireEvent.click(screen.getByText("Build controls"));
  await waitFor(() =>
    expect(screen.getByText("Build controls").closest("details")?.open).toBe(
      true,
    ),
  );
}

it("retains the task identity, original owner and dependencies across execution segments", async () => {
  const { open } = setup([
    task,
    {
      ...task,
      id: "task-0",
      invocation_id: null,
      status: "accepted",
      contract: {
        ...(task.contract as object),
        task: "Define input interface",
        depends_on: [],
      },
    },
  ]);
  await expand();
  expect(screen.getAllByText("src/controls.ts").length).toBeGreaterThan(0);
  expect(screen.getByText("task-1")).toBeTruthy();
  expect(screen.getAllByText("Define input interface").length).toBeGreaterThan(
    1,
  );
  fireEvent.click(screen.getByRole("button", { name: "Open agent output" }));
  expect(open).toHaveBeenCalledWith("inv-1");
});

it("sends supplementary context through the versioned bridge and waits for delivery confirmation", async () => {
  const { mutate } = setup();
  await expand();
  fireEvent.change(screen.getByLabelText("Message to this Agent"), {
    target: { value: "Use the agreed keyboard interface." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(1));
  expect(mutate.mock.calls[0][0]).toBe("sendAgentTaskMessage");
  expect(mutate.mock.calls[0][1]).toMatchObject({
    path: { task_id: "task-1" },
    body: {
      expected_revision: 3,
      expected_generation: 2,
      kind: "context",
      content: "Use the agreed keyboard interface.",
    },
  });
  expect(
    screen.getByText(
      "Message queued; the Agent will receive it at a safe boundary.",
    ),
  ).toBeTruthy();
  expect(screen.queryByText("Delivered")).toBeNull();
});

it("retries an uncertain message response with the same identity and frozen request", async () => {
  const { mutate, rerender } = setup();
  await expand();
  mutate.mockRejectedValueOnce(new Error("Connection interrupted"));
  fireEvent.change(screen.getByLabelText("Message to this Agent"), {
    target: { value: "Keep keyboard navigation." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await screen.findByText("Connection interrupted");
  rerender([{ ...task, revision: 4 }]);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[1][1]).toEqual(mutate.mock.calls[0][1]);
});

it("requires an explicit cancellation and does not pretend the task already stopped", async () => {
  const { mutate } = setup();
  await expand();
  fireEvent.click(screen.getByRole("button", { name: "Cancel subtask" }));
  expect(mutate).not.toHaveBeenCalled();
  const confirmation = screen.getByRole("group", {
    name: "Cancel this subtask?",
  });
  fireEvent.click(
    within(confirmation).getByRole("button", { name: "Confirm cancellation" }),
  );
  await waitFor(() =>
    expect(mutate).toHaveBeenCalledWith(
      "cancelAgentTask",
      expect.objectContaining({
        body: { expected_revision: 3, expected_generation: 2 },
      }),
    ),
  );
  expect(
    screen.getByText(
      "Cancellation requested; waiting for the Agent to stop safely.",
    ),
  ).toBeTruthy();
});

it("disables task mutation after the development run finishes", async () => {
  setup([task], { status: "succeeded" });
  await expand();
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "Cancel subtask" })).toBeNull();
});

it("preserves an uncertain send across collapsing the task card", async () => {
  const { mutate } = setup();
  await expand();
  mutate.mockRejectedValueOnce(new Error("Connection interrupted"));
  fireEvent.change(screen.getByLabelText("Message to this Agent"), {
    target: { value: "Preserve the interface." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await screen.findByText("Connection interrupted");
  fireEvent.click(screen.getByText("Build controls"));
  await waitFor(() =>
    expect(screen.getByText("Build controls").closest("details")?.open).toBe(
      false,
    ),
  );
  await expand();
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[1][1]).toEqual(mutate.mock.calls[0][1]);
});

it("allows an explicit retry with the refreshed revision after a definitive version rejection", async () => {
  const { mutate, rerender } = setup();
  await expand();
  mutate.mockRejectedValueOnce(
    new ServiceError({
      code: "version_conflict",
      status: 412,
      message: "The task revision changed.",
      retryable: false,
    }),
  );
  fireEvent.change(screen.getByLabelText("Message to this Agent"), {
    target: { value: "Use the stable interface." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await screen.findByText("The task revision changed.");
  rerender([{ ...task, revision: 4 }]);
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(mutate).toHaveBeenCalledTimes(2));
  expect(mutate.mock.calls[1][1]?.body).toMatchObject({ expected_revision: 4 });
  expect(mutate.mock.calls[1][1]?.headers?.["Idempotency-Key"]).not.toBe(
    mutate.mock.calls[0][1]?.headers?.["Idempotency-Key"],
  );
});

it("preserves the original assignment but suspends child controls during main takeover", async () => {
  setup([{ ...task, result: { temporary_main: true } }]);
  await expand();
  expect(
    screen.getByText(
      "Temporarily handled by the main Agent; the original assignment is retained.",
    ),
  ).toBeTruthy();
  expect(
    (screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "Cancel subtask" })).toBeNull();
});

it("loads later message pages and updates delivery receipts without user refresh", async () => {
  const { context } = setup();
  act(() => {
    context.api.set(
      "listAgentTaskMessages",
      { path: { task_id: "task-1" } },
      {
        items: [{ id: "m1", content: "Earlier context", delivered: false }],
        next_cursor: 100,
      },
    );
    context.api.set(
      "listAgentTaskMessages",
      { path: { task_id: "task-1" }, query: { cursor: 100 } },
      {
        items: [{ id: "m2", content: "Latest context", delivered: false }],
        next_cursor: null,
      },
    );
  });
  await expand();
  expect(screen.getByText("Latest context")).toBeTruthy();
  act(() =>
    context.api.set(
      "listAgentTaskMessages",
      { path: { task_id: "task-1" }, query: { cursor: 100 } },
      {
        items: [{ id: "m2", content: "Latest context", delivered: true }],
        next_cursor: null,
      },
    ),
  );
  expect(screen.getByText("Delivered")).toBeTruthy();
  expect(screen.getByText("Pending delivery")).toBeTruthy();
});

it("distinguishes service verification from developer work awaiting acceptance", () => {
  setup([{ ...task, managed_by: "verification", status: "succeeded" }]);
  expect(screen.getByText("Automatic verification")).toBeTruthy();
  expect(screen.getByText("Check completed")).toBeTruthy();
  expect(screen.queryByText("Awaiting acceptance")).toBeNull();
});
