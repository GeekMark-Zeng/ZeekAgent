// @vitest-environment jsdom
import { selectSessionAgent } from "./session-agent-helpers";
import type { ReactNode } from "react";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { ConversationPage } from "../../apps/studio/src/features/conversation/ConversationPage";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const owners = vi.hoisted(() => ({ failed: false, retry: vi.fn() }));
const runtime = vi.hoisted(() => ({ status: "succeeded" }));
vi.mock("../../apps/studio/src/features/conversation/ContextOwner", async (load) => {
  const actual =
    await load<typeof import("../../apps/studio/src/features/conversation/ContextOwner")>();
  return {
    ...actual,
    useContextOwner: (...args: Parameters<typeof actual.useContextOwner>) => ({
      ...actual.useContextOwner(...args),
      failed: owners.failed,
      retry: owners.retry,
    }),
  };
});

vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({
    panels,
    toolbar,
    sessionHeader,
  }: {
    panels: { conversation: ReactNode; trace: ReactNode };
    toolbar: ReactNode;
    sessionHeader: ReactNode;
  }) => (
    <>
      <section aria-label="Session controls">{toolbar}</section>
      <header>{sessionHeader}</header>
      {panels.conversation}
      <section aria-label="Trace inspector">{panels.trace}</section>
    </>
  ),
}));
vi.mock("../../apps/studio/src/features/conversation/Composer", () => ({
  Composer: () => null,
}));
vi.mock("../../apps/studio/src/features/conversation/RunTracePanel", () => ({
  RunTracePanel: ({
    selectedInvocationId,
  }: {
    selectedInvocationId?: string;
  }) => <p>{selectedInvocationId || "Main Agent trace"}</p>,
}));
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
  useRunStream: () => ({
    loaded: true,
    revision: 1,
    run: { id: "run", status: runtime.status, generation: 1 },
    messages: [
      {
        id: "answer",
        role: "assistant",
        invocation_id: "main",
        content_blocks: [{ type: "text", text: "The result is ready." }],
      },
    ],
    invocations: [
      {
        id: "main",
        kind: "main_agent",
        agent_ref: "builtin:zeekagent",
        status: "succeeded",
      },
      {
        id: "child",
        kind: "subagent",
        parent_id: "main",
        agent_ref: "builtin:tester",
        status: "succeeded",
      },
    ],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    activeTools: [],
  }),
}));
beforeEach(() => {
  owners.failed = false;
  runtime.status = "succeeded";
  owners.retry.mockClear();
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
});

it("offers a retry when Agent ownership cannot be loaded for the trace", () => {
  owners.failed = true;
  mount();
  const trace = within(screen.getByRole("region", { name: "Trace inspector" }));
  expect(trace.getByText("Some Agents could not be loaded.")).toBeTruthy();
  fireEvent.click(trace.getByRole("button", { name: "Retry" }));
  expect(owners.retry).toHaveBeenCalledOnce();
});
afterEach(() => {
  cleanup();
  localStorage.clear();
});
function mount() {
  const client = clientContext({ connected: false });
  client.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    {
      id: "s1",
      active_run_id: "run",
    },
  );
  return render(
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ConversationPage />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("removes the stage strip while retaining session actions", () => {
  mount();
  const controls = within(
    screen.getByRole("region", { name: "Session controls" }),
  );
  expect(controls.queryByText("Verify")).toBeNull();
  expect(controls.queryByText("Summary")).toBeNull();
  expect(
    controls.getByRole("button", { name: "Fork this session" }),
  ).toBeTruthy();
});

it("does not place an Agent-running status banner above the composer", () => {
  runtime.status = "running";
  mount();
  expect(screen.queryByLabelText("Agent activity")).toBeNull();
  expect(screen.queryByText("Agent is running")).toBeNull();
  expect(screen.getByText("The result is ready.")).toBeTruthy();
});

it("follows the visible Agent in the trace and returns to main on child close", () => {
  mount();
  const trace = within(screen.getByRole("region", { name: "Trace inspector" }));
  expect(trace.getByText("Main Agent trace")).toBeTruthy();
  selectSessionAgent("tester");
  expect(trace.getByText("child")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Back to main session" }));
  expect(trace.getByText("Main Agent trace")).toBeTruthy();
});
