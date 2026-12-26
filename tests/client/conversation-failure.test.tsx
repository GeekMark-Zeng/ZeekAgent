// @vitest-environment jsdom
import type { ReactNode } from "react";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { BridgeEvent } from "../../packages/client-sdk/protocol";
import type { RecordValue } from "../../packages/client-core/records";

const bridge = vi.hoisted(() => ({ request: vi.fn(), subscribe: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});
const capabilityError =
  "This stage requires structured output or tool calling support.";

function setup(initial: RecordValue = { status: "succeeded" }, effectiveRun?: string) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext({ selectedSessionId: crypto.randomUUID() });
  const session = {
    id: context.selectedSessionId,
    version: 1,
    workspace_id: "ws",
    active_run_id: null,
  };
  const runs: Record<string, RecordValue> = {
    first: {
      id: "first",
      turn_id: "turn-first",
      generation: 1,
      version: 1,
      ...initial,
    },
  };
  let ordinal = 1;
  const streams = new Map<string, (event: BridgeEvent) => void>();
  bridge.subscribe.mockImplementation((scope, callback) => {
    streams.set(scope.run_id, callback);
    return () => streams.delete(scope.run_id);
  });
  const reply = {
    id: "answer",
    role: "assistant",
    status: "completed",
    content_blocks: [{ type: "text", text: "First reply" }],
  };
  bridge.request.mockImplementation(async (operation, options = {}) => {
    let data: unknown = { items: [] };
    if (operation === "getSession") data = session;
    if (operation === "getWorkspaceAvailability")
      data = { status: "available" };
    if (operation === "listTurns") data = { items: [{ id: "turn-first", effective_run_id: effectiveRun }] };
    if (["listSessionRuns", "listTurnRuns"].includes(operation))
      data = { items: [runs.first] };
    if (operation === "listMessages") data = { items: [reply] };
    if (operation === "getRun") data = runs[options.path.run_id];
    if (operation === "getRunSnapshot")
      data = {
        run: runs[options.path.run_id],
        snapshot_cursor: "snapshot",
        snapshot_version: 10,
        messages: [reply],
        approvals: [],
        questions: [],
        inputs: [],
        invocations: [],
      };
    if (operation === "createTurn") {
      const id = `followup-${++ordinal}`;
      runs[id] = {
        id,
        turn_id: `turn-${ordinal}`,
        status: "queued",
        version: 1,
        generation: 1,
      };
      data = { run_id: id, turn_id: runs[id].turn_id, status: "queued" };
    }
    return {
      data,
      status: operation === "createTurn" ? 202 : 200,
      headers: {},
    };
  });
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  return { context, streams };
}

it("reopens the effective run directly without paging through every turn and retry", async () => {
  const { streams } = setup(undefined, "first");
  await waitFor(() => expect(streams.has("first")).toBe(true));
  expect(bridge.request).toHaveBeenCalledWith(
    "listTurns", expect.objectContaining({ query: expect.objectContaining({ latest_only: true }) }),
  );
  expect(bridge.request.mock.calls.some(([op]) => op === "listTurnRuns")).toBe(false);
});

it("shows a failed follow-up from the native event stream and permits another turn", async () => {
  const { streams } = setup();
  await waitFor(() => expect(streams.has("first")).toBe(true));
  const input = screen.getByRole("textbox", {
    name: "Message",
  }) as HTMLTextAreaElement;
  fireEvent.change(input, { target: { value: "Build a small game" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(streams.has("followup-2")).toBe(true));
  act(() =>
    streams.get("followup-2")!({
      type: "stream_event",
      subscription_id: "test",
      cursor: "failed",
      event: {
        event_id: "failure",
        sequence: 11,
        type: "run.finished",
        timestamp: "2026-09-19T12:51:47Z",
        run_id: "followup-2",
        generation: 1,
        payload: { status: "failed", version: 9, reason: capabilityError },
      },
    }),
  );
  expect(screen.getByRole("alert").textContent).toContain(capabilityError);
  expect(screen.getByText("First reply")).toBeTruthy();
  expect(input.readOnly).toBe(false);
  fireEvent.change(input, { target: { value: "Try another task" } });
  fireEvent.click(screen.getByRole("button", { name: "Send message" }));
  await waitFor(() => expect(streams.has("followup-3")).toBe(true));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "createTurn",
    ),
  ).toHaveLength(2);
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "submitRunInput",
    ),
  ).toBe(false);
});

it("shows the failed phase after reopening without an execution details dialog", async () => {
  const { context, streams } = setup({
    status: "failed",
    phases: [
      {
        phase: "intent",
        generation: 1,
        status: "failed",
        reason: "Intent analysis did not return a valid decision.",
      },
    ],
  });
  await waitFor(() => expect(streams.has("first")).toBe(true));
  expect(screen.getByRole("alert").textContent).toContain(
    "Intent analysis did not return a valid decision.",
  );
  expect(
    screen.queryByRole("button", { name: "View failure details" }),
  ).toBeNull();
  expect(context.openAction).not.toHaveBeenCalled();
});

it("identifies a failed run even when no detailed reason is available", async () => {
  const { streams } = setup({ status: "failed" });
  await waitFor(() => expect(streams.has("first")).toBe(true));
  expect(screen.getByRole("alert").textContent).toContain(
    "The run failed. Check the trace for execution details.",
  );
});

it("keeps an unverified reply readable without a runtime error or an automatic restart", async () => {
  const { streams } = setup({
    status: "failed", reason: "Verification did not establish all requirements.",
    phases: [
      { phase: "verify", generation: 1, status: "failed" },
      { phase: "response", generation: 1, status: "completed",
        details: { verification: "blocked", delivery: { final_message_id: "answer" } } },
    ],
  });
  await waitFor(() => expect(streams.has("first")).toBe(true));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("First reply")).toBeTruthy();
  expect(screen.getByRole("textbox", { name: "Message" }).hasAttribute("readonly")).toBe(false);
  expect(bridge.request.mock.calls.some(([op]) => ["resumeRun", "retryRun"].includes(op))).toBe(false);
});

it("does not report a failed phase from an earlier generation as the current cause", async () => {
  const { streams } = setup({
    status: "failed",
    generation: 2,
    phases: [
      {
        phase: "intent",
        generation: 1,
        status: "failed",
        reason: "An obsolete failure",
      },
    ],
  });
  await waitFor(() => expect(streams.has("first")).toBe(true));
  expect(screen.getByRole("alert").textContent).toContain("Run failed");
  expect(screen.queryByText("An obsolete failure")).toBeNull();
});
