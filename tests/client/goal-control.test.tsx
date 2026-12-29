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
import { Composer } from "../../apps/studio/src/features/conversation/Composer";
import { goalCommand } from "../../packages/client-core/conversation/goal-command";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { record, type RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn(), uploadFile: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
beforeEach(() => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "listSessionDevelopments"
        ? {
            items: [
              {
                id: "development-1",
                status: "active",
                verification_policy: { strategy: "goal", revision: 3 },
              },
            ],
          }
        : {},
  }));
});
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function setup(session: RecordValue = {}, run: RecordValue = {}) {
  const context = clientContext();
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <Composer
          session={session}
          run={run}
          draftKey={crypto.randomUUID()}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return context;
}

it("applies a standalone Sim command locally on the first Enter", async () => {
  const context = setup();
  const input = screen.getByRole("textbox", { name: "Message" }) as HTMLTextAreaElement;
  fireEvent.change(input, { target: { value: "/sim" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(input.value).toBe(""));
  expect(screen.getByRole("button", { name: "New task mode" }).textContent).toContain("Sim");
  expect(context.openAction).not.toHaveBeenCalled();
  expect(bridge.request.mock.calls.map(call => call[0])).not.toContain("createSessionFromMessage");
});

it("starts a standard draft with independent Goal review from the picker and preserves the typed message", async () => {
  bridge.request.mockImplementation(async operation => ({
    status: 200, headers: {}, data: operation === "getWorkspaceAvailability" ? { status: "available" } : {},
  }));
  const context = setup({ workspace_id: "ws" });
  const started = { session: { id: "new" }, run: { run_id: "first", harness_selection_applied: true } };
  const create = vi.spyOn(context.api, "mutate").mockResolvedValueOnce({ status: 201, headers: {}, data: started });
  vi.spyOn(context.api, "acceptSessionStart").mockReturnValue(started.session);
  const input = screen.getByRole("textbox", { name: "Message" });
  const text = "Verify the saved draft.";
  fireEvent.change(input, { target: { value: text } });
  const mode = screen.getByRole("button", { name: "New task mode" });
  fireEvent.click(mode);
  fireEvent.click(await screen.findByRole("option", { name: "Goal" }));
  expect(create).not.toHaveBeenCalled();
  const send = screen.getByRole("button", { name: "Send message" }) as HTMLButtonElement;
  await waitFor(() => expect(send.disabled).toBe(false));
  fireEvent.click(send);
  await waitFor(() => expect(create).toHaveBeenCalledTimes(1));
  expect(create.mock.calls[0][0]).toBe("createSessionFromMessage");
  expect(create.mock.calls[0][1]?.body).toMatchObject({
    harness_mode: "standard",
    verification_strategy: "goal",
    input: { content_blocks: [{ type: "text", text }] },
  });
  await waitFor(() => expect(screen.queryByRole("button", { name: "Turn off Goal" })).toBeNull());
});

it("cannot modify a running development through the new task picker", async () => {
  setup({ id: "session", version: 1 }, {
    id: "current", development_id: "development-1", status: "running", generation: 1,
  });
  await screen.findByRole("button", { name: "Turn off Goal" });
  fireEvent.click(screen.getByRole("button", { name: "New task mode" }));
  await screen.findByRole("option", { name: "Standard mode" });
  expect(screen.queryByRole("option", { name: "Goal" })).toBeNull();
});

it("selects Standard for a Goal draft and restores Sim when Goal is turned off", async () => {
  setup();
  const input = screen.getByRole("textbox", { name: "Message" });
  const send = (value: string) => {
    fireEvent.change(input, { target: { value } });
    fireEvent.keyDown(input, { key: "Enter" });
  };
  const mode = () => screen.getByRole("button", { name: "New task mode" });
  send("/sim");
  await waitFor(() => expect(mode().textContent).toContain("Sim"));
  send("/goal on");
  const goal = await screen.findByRole("button", { name: "Turn off Goal" });
  expect(mode().textContent).toContain("Standard mode");
  expect(mode().hasAttribute("disabled")).toBe(true);
  fireEvent.click(goal);
  await waitFor(() => expect(mode().textContent).toContain("Sim"));
  expect(mode().hasAttribute("disabled")).toBe(false);
});

it("recognizes only complete trusted Goal commands and rejects unsupported arguments", () => {
  expect(goalCommand(" /goal ")).toBe("on");
  expect(goalCommand("/goal off")).toBe("off");
  expect(goalCommand("/goal status")).toBe("status");
  expect(goalCommand("/goal forever")).toBe("invalid");
  expect(goalCommand("Explain /goal")).toBeNull();
  expect(goalCommand("```/goal``` ")).toBeNull();
  expect(goalCommand("/goalkeeper")).toBeNull();
});

it("enables draft Goal without a workspace, parameter dialog, model request or empty run", async () => {
  const context = setup();
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "/goal on" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(
    await screen.findByRole("button", { name: "Turn off Goal" }),
  ).toBeTruthy();
  expect(context.openAction).not.toHaveBeenCalled();
  expect(
    bridge.request.mock.calls.some(([operation]) =>
      [
        "createTurn",
        "createSessionFromMessage",
        "submitRunInput",
        "executeCommand",
      ].includes(operation),
    ),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: "Turn off Goal" }));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Turn off Goal" })).toBeNull(),
  );
});

it("keeps the active badge until the service acknowledges the exact versioned off command", async () => {
  let acknowledge: (value: unknown) => void = () => {};
  const context = setup(
    { id: "session-1", version: 1 },
    {
      id: "run-1",
      development_id: "development-1",
      status: "running",
      generation: 2,
    },
  );
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation((operation, options) =>
    operation === "executeCommand"
      ? new Promise((resolve) => {
          acknowledge = resolve;
        })
      : original(operation, options),
  );
  const badge = await screen.findByRole("button", { name: "Turn off Goal" });
  fireEvent.click(badge);
  await waitFor(() => expect(badge.getAttribute("aria-busy")).toBe("true"));
  expect(screen.getByRole("button", { name: "Turn off Goal" })).toBeTruthy();
  const options = bridge.request.mock.calls.find(
    ([operation]) => operation === "executeCommand",
  )![1];
  expect(options.body).toEqual({
    name: "goal",
    session_id: "session-1",
    args: {
      action: "off",
      development_id: "development-1",
      run_id: "run-1",
      expected_generation: 2,
      expected_policy_revision: 3,
    },
  });
  expect(record(options).requestId).toBeTruthy();
  acknowledge({
    status: 200,
    headers: {},
    data: {
      kind: "data",
      data: {
        policy: { strategy: "standard", revision: 4 },
        admissions_used: 2,
      },
    },
  });
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: "Turn off Goal" })).toBeNull(),
  );
  expect(context.openAction).not.toHaveBeenCalled();
});

it("shows current Goal progress without submitting another model turn", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation((operation, options) =>
    operation === "executeCommand"
      ? Promise.resolve({
          status: 200,
          headers: {},
          data: {
            kind: "data",
            data: {
              policy: { strategy: "goal", revision: 3 },
              admissions_used: 4,
              progress: { passed: 3, total: 5 },
            },
          },
        })
      : original(operation, options),
  );
  const context = setup(
    { id: "session-status", version: 1 },
    {
      id: "run-status",
      development_id: "development-1",
      generation: 1,
      status: "running",
    },
  );
  await screen.findByRole("button", { name: "Turn off Goal" });
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "/goal status" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "Goal status: Goal · 4 independent reviews · 3/5 verified items",
    ),
  );
  await waitFor(() => expect((input as HTMLTextAreaElement).value).toBe(""));
  fireEvent.change(input, { target: { value: "/goal status" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.filter(([name]) => name === "executeCommand"),
    ).toHaveLength(2),
  );
  const reads = bridge.request.mock.calls.filter(
    ([name]) => name === "executeCommand",
  );
  expect(reads[0][1].requestId).not.toBe(reads[1][1].requestId);
  expect(
    bridge.request.mock.calls.some(([name]) => name === "submitRunInput"),
  ).toBe(false);
});

it("preserves a newer task list and policy when a previous Goal command returns late", async () => {
  const session = { id: "goal-race", version: 1 };
  const run = { id: "run", development_id: "development-1", generation: 1, status: "running" };
  let finish!: (value: unknown) => void;
  let items = [{ id: run.development_id, status: "active", verification_policy: { strategy: "goal", revision: 3 } }];
  bridge.request.mockImplementation(async op => op === "executeCommand"
    ? new Promise(resolve => { finish = resolve; })
    : { status: 200, headers: {}, data: op === "listSessionDevelopments" ? { items } : {} });
  const context = setup(session, run);
  fireEvent.click(await screen.findByRole("button", { name: "Turn off Goal" }));
  await waitFor(() => expect(finish).toBeTypeOf("function"));
  items = [
    { id: run.development_id, status: "active", verification_policy: { strategy: "goal", revision: 5 } },
    { id: "newer-task", status: "active", verification_policy: { strategy: "standard", revision: 1 } },
  ];
  const options = { path: { session_id: session.id } };
  act(() => context.api.set("listSessionDevelopments", options, { items }));
  await act(async () => finish({ status: 200, headers: {}, data: {
    kind: "data", data: { policy: { strategy: "standard", revision: 4 } },
  } }));
  expect(context.api.snapshot(context.api.key("listSessionDevelopments", options)).data).toEqual({ items });
  expect(screen.getByRole("button", { name: "Turn off Goal" })).toBeTruthy();
  expect(context.notice).not.toHaveBeenCalledWith("Goal is off.");
});

it("allows a trusted Goal command while ordinary steering is blocked for a queued run", async () => {
  const original = bridge.request.getMockImplementation()!;
  bridge.request.mockImplementation((operation, options) =>
    operation === "executeCommand"
      ? Promise.resolve({
          status: 200,
          headers: {},
          data: {
            kind: "data",
            data: { policy: { strategy: "goal", revision: 4 } },
          },
        })
      : original(operation, options),
  );
  setup(
    { id: "session-queued", version: 1 },
    {
      id: "run-queued",
      development_id: "development-1",
      generation: 1,
      status: "queued",
    },
  );
  await screen.findByRole("button", { name: "Turn off Goal" });
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, {
    target: { value: "Ordinary steering remains queued." },
  });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(
    bridge.request.mock.calls.some(([name]) => name === "submitRunInput"),
  ).toBe(false);
  fireEvent.change(input, { target: { value: "/goal on" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.filter(([name]) => name === "executeCommand"),
    ).toHaveLength(1),
  );
  expect(
    bridge.request.mock.calls.some(([name]) =>
      ["submitRunInput", "createTurn", "cancelRun"].includes(name),
    ),
  ).toBe(false);
  expect((input as HTMLTextAreaElement).value).toBe("");
});

it("reads the delivered task's Goal progress without carrying Goal into the next task", async () => {
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data:
      operation === "listSessionDevelopments"
        ? {
            items: [
              {
                id: "development-1",
                status: "completed",
                verification_policy: { strategy: "goal", revision: 3 },
              },
            ],
          }
        : {
            kind: "data",
            data: {
              policy: { strategy: "goal", revision: 3 },
              admissions_used: 4,
              progress: { passed: 5, total: 5 },
            },
          },
  }));
  const context = setup(
    { id: "session-delivered", version: 1 },
    {
      id: "run-delivered",
      development_id: "development-1",
      generation: 1,
      status: "succeeded",
    },
  );
  await waitFor(() =>
    expect(
      bridge.request.mock.calls.some(
        ([name]) => name === "listSessionDevelopments",
      ),
    ).toBe(true),
  );
  const input = screen.getByRole("textbox", { name: "Message" });
  fireEvent.change(input, { target: { value: "/goal status" } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(context.notice).toHaveBeenCalledWith(
      "Goal status: Goal · 4 independent reviews · 5/5 verified items",
    ),
  );
  expect(screen.queryByRole("button", { name: "Turn off Goal" })).toBeNull();
  expect(
    bridge.request.mock.calls.some(([name]) =>
      ["submitRunInput", "createTurn", "createSessionFromMessage"].includes(
        name,
      ),
    ),
  ).toBe(false);
});
