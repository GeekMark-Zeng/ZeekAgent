// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useState } from "react";
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { type RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";
import { ServiceError } from "../../packages/client-sdk/protocol";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({ status: 200, headers: {}, data: {} });
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(
  status = "running",
  extra: RecordValue = {},
  onSteeringAccepted = vi.fn(),
  workspaceId = "",
) {
  const context = clientContext();
  const session = {
    id: crypto.randomUUID(),
    version: 1,
    workspace_id: workspaceId || null,
  };
  const run = { id: "run-1", status, version: 4, generation: 2, ...extra };
  function Harness({ current }: { current: RecordValue }) {
    const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
      null,
    );
    return (
      <>
        <div className="session-runtime-controls" ref={setToolbarTarget} />
        <Composer
          session={session}
          run={current}
          onRun={vi.fn()}
          onSteeringAccepted={onSteeringAccepted}
          toolbarTarget={toolbarTarget}
        />
      </>
    );
  }
  const view = (current: RecordValue) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Harness current={current} />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const rendered = render(view(run));
  return { ...rendered, context, run, view };
}

it("publishes the server-confirmed steering receipt before any boundary event", async () => {
  const accepted = {
    id: "input_guidance",
    run_id: "run-1",
    kind: "steer",
    status: "pending",
    version: 1,
    input: {
      content_blocks: [{ type: "text", text: "Keep keyboard support" }],
    },
  };
  const onSteeringAccepted = vi.fn();
  setup("running", {}, onSteeringAccepted);
  let accept: (value: unknown) => void = () => {};
  bridge.request.mockImplementation((operation) =>
    operation === "submitRunInput"
      ? new Promise((resolve) => {
          accept = resolve;
        })
      : Promise.resolve({ status: 200, headers: {}, data: {} }),
  );
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep keyboard support" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onSteeringAccepted).not.toHaveBeenCalled();
  accept({ status: 202, headers: {}, data: accepted });
  await waitFor(() =>
    expect(onSteeringAccepted).toHaveBeenCalledExactlyOnceWith(accepted),
  );
});

it("does not acknowledge rejected steering and keeps the unsent draft", async () => {
  const onSteeringAccepted = vi.fn();
  setup("running", {}, onSteeringAccepted);
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "submitRunInput")
      throw new Error("The run changed before receipt.");
    return { status: 200, headers: {}, data: {} };
  });
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this unsent update" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(
    await screen.findByText("The run changed before receipt."),
  ).toBeTruthy();
  expect(onSteeringAccepted).not.toHaveBeenCalled();
  expect((input as HTMLTextAreaElement).value).toBe("Keep this unsent update");
});

it("refreshes a rejected run version and acknowledges the same steering once", async () => {
  const onSteeringAccepted = vi.fn();
  setup("running", {}, onSteeringAccepted);
  let submissions = 0;
  bridge.request.mockImplementation(async (operation) => {
    if (operation === "getRun")
      return {
        status: 200,
        headers: {},
        data: {
          id: "run-1",
          version: 5,
          generation: 2,
          status: "running",
        },
      };
    if (operation === "submitRunInput") {
      if (++submissions === 1)
        throw new ServiceError({
          code: "version_conflict",
          message: "The run version changed.",
          status: 412,
          retryable: false,
        });
      return {
        status: 202,
        headers: {},
        data: {
          id: "input_guidance",
          run_id: "run-1",
          kind: "steer",
          status: "pending",
        },
      };
    }
    return { status: 200, headers: {}, data: {} };
  });
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep the same task" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(onSteeringAccepted).toHaveBeenCalledOnce());
  const calls = bridge.request.mock.calls.filter(
    ([operation]) => operation === "submitRunInput",
  );
  expect(calls).toHaveLength(2);
  expect(calls[0][1].body).toEqual(calls[1][1].body);
  expect(calls[1][1].headers).toEqual({ "If-Match": '"5"' });
  expect(screen.queryByText("The run version changed.")).toBeNull();
});

it("replaces Send with Stop during a run and restores Send when it finishes", () => {
  const { rerender, run, view } = setup();
  expect(screen.getByRole("button", { name: "Cancel run" })).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
  rerender(view({ ...run, status: "succeeded" }));
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
  expect(screen.getByRole("button", { name: "Send message" })).toBeTruthy();
});

it("resumes a paused run once using its current confirmed checkpoint and preserves the draft", async () => {
  const checkpoint = {
    thread_id: "thread",
    checkpoint_ns: "",
    checkpoint_id: "point",
  };
  setup("paused", { checkpoint_ref: checkpoint, checkpoint_sync: "confirmed" });
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getRun"
        ? {
            id: "run-1",
            status: "paused",
            version: 9,
            generation: 2,
            checkpoint_ref: checkpoint,
            checkpoint_sync: "confirmed",
          }
        : { run_id: "run-1" },
  }));
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this draft" } });
  const resume = screen.getByRole("button", { name: "Resume run" });
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
  fireEvent.click(resume);
  fireEvent.click(resume);
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "resumeRun",
      expect.objectContaining({
        path: { run_id: "run-1" },
        headers: { "If-Match": '"9"' },
        body: {
          expected_version: 9,
          expected_generation: 2,
          action: "continue",
          checkpoint_ref: checkpoint,
        },
      }),
    ),
  );
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "resumeRun",
    ),
  ).toHaveLength(1);
  expect((input as HTMLTextAreaElement).value).toBe("Keep this draft");
});

it("does not resume without a confirmed checkpoint", () => {
  setup("paused", { checkpoint_sync: "pending" });
  expect(
    (screen.getByRole("button", { name: "Resume run" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  expect(screen.queryByRole("button", { name: "Cancel run" })).toBeNull();
});

it("submits cancellation once while awaiting its response and preserves the draft", async () => {
  setup();
  bridge.request.mockImplementation((operation) =>
    operation === "cancelRun"
      ? new Promise(() => {})
      : Promise.resolve({ status: 200, headers: {}, data: {} }),
  );
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this draft" } });
  const stop = screen.getByRole("button", {
    name: "Cancel run",
  }) as HTMLButtonElement;
  fireEvent.click(stop);
  fireEvent.click(stop);
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "cancelRun",
    ),
  ).toHaveLength(1);
  expect(bridge.request).toHaveBeenCalledWith("cancelRun", {
    path: { run_id: "run-1" },
    headers: { "If-Match": '"4"' },
    body: { expected_version: 4, expected_generation: 2 },
  });
  expect(stop.disabled).toBe(true);
  expect((input as HTMLTextAreaElement).value).toBe("Keep this draft");
});

it("cancels a queued run once without submitting another turn or steering", async () => {
  setup("queued");
  bridge.request.mockImplementation((operation) =>
    operation === "cancelRun"
      ? new Promise(() => {})
      : Promise.resolve({ status: 200, headers: {}, data: {} }),
  );
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this unsent draft" } });
  const stop = screen.getByRole("button", {
    name: "Cancel run",
  }) as HTMLButtonElement;
  expect(stop.disabled).toBe(false);
  fireEvent.click(stop);
  fireEvent.click(stop);
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith("cancelRun", {
      path: { run_id: "run-1" },
      headers: { "If-Match": '"4"' },
      body: { expected_version: 4, expected_generation: 2 },
    }),
  );
  const effects = bridge.request.mock.calls.filter(([operation]) =>
    ["cancelRun", "createTurn", "submitRunInput"].includes(operation),
  );
  expect(effects).toHaveLength(1);
  expect(stop.disabled).toBe(true);
  expect((input as HTMLTextAreaElement).value).toBe("Keep this unsent draft");
});

it("keeps Enter available for steering while Stop occupies the action button", async () => {
  setup();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Use a smaller change" } });
  expect(
    screen.getByText("Press Enter to steer the running task"),
  ).toBeTruthy();
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "submitRunInput",
      expect.objectContaining({
        path: { run_id: "run-1" },
        body: expect.objectContaining({
          kind: "steer",
          expected_generation: 2,
          input: expect.objectContaining({
            content_blocks: [{ type: "text", text: "Use a smaller change" }],
          }),
        }),
      }),
    ),
  );
  expect(screen.queryByRole("button", { name: "Send message" })).toBeNull();
});

it("blocks Enter steering and repeated cancellation while the run is stopping", () => {
  setup("cancelling");
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Keep this for later" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "submitRunInput",
    ),
  ).toBe(false);
  expect(
    (screen.getByRole("button", { name: "Stopping…" }) as HTMLButtonElement)
      .disabled,
  ).toBe(true);
});

it("keeps Enter available to queue a new turn while the current run is active", async () => {
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "getWorkspaceAvailability" ? { status: "available" } : {},
  }));
  setup("running", {}, vi.fn(), "ws");
  const action = screen.getByRole("button", {
    name: "Message action while running",
  });
  expect(action.closest(".session-runtime-controls")).toBeTruthy();
  fireEvent.click(action);
  fireEvent.click(screen.getByRole("option", { name: "Queue" }));
  expect(screen.getByText("Press Enter to queue the next turn")).toBeTruthy();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "Then update the docs" } });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "getWorkspaceAvailability",
      expect.anything(),
    ),
  );
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(bridge.request).toHaveBeenCalledWith(
      "createTurn",
      expect.objectContaining({
        body: expect.objectContaining({ busy_action: "queue" }),
      }),
    ),
  );
});
