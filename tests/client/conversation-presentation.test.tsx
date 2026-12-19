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
import { CompactConversationMessages } from "../../apps/studio/src/features/conversation/CompactConversationMessages";
import { ConversationTimeline } from "../../apps/studio/src/features/conversation/ConversationTimeline";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../../packages/client-core/records";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
const stream = vi.hoisted(() => ({
  value: {
    loaded: false,
    run: {},
    messages: [],
    invocations: [],
    approvals: [],
    questions: [],
    inputs: [],
    events: [],
    activeTools: [],
    revision: 0,
    streamState: "recovering",
  } as Record<string, unknown>,
}));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);
vi.mock("../../apps/studio/src/state/use-run-stream", () => ({
  useRunStream: () => stream.value,
}));
vi.mock("../../apps/studio/src/features/docking/DockLayout", () => ({
  DockLayout: ({ panels }: { panels: { conversation: ReactNode } }) =>
    panels.conversation,
}));
vi.mock("../../apps/studio/src/features/conversation/Composer", () => ({
  Composer: () => null,
}));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

function shell(children: ReactNode, client = clientContext()) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return (
    <PreferencesProvider>
      <ClientTestContext value={client}>{children}</ClientTestContext>
    </PreferencesProvider>
  );
}

const running = {
  id: "run",
  turn_id: "turn",
  generation: 1,
  status: "running",
};
const call: RecordValue = {
  id: "call",
  role: "assistant",
  status: "completed",
  session_id: "s1",
  turn_id: "turn",
  invocation_id: "main",
  created_at: "2026-10-25T00:00:00Z",
  content_blocks: [
    {
      block_id: "tool",
      type: "tool_call",
      tool_call_id: "one",
      tool_name: "read_file",
    },
  ],
};

it("does not expose a cached partial transcript while its complete snapshot is loading", () => {
  stream.value = { ...stream.value, loaded: false, run: {}, messages: [] };
  const client = clientContext({ connected: false });
  client.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", active_run_id: "run" },
  );
  client.api.set(
    "listMessages",
    { path: { session_id: "s1" } },
    {
      items: [
        {
          id: "partial",
          role: "assistant",
          content_blocks: [{ type: "text", text: "Stale partial process" }],
        },
      ],
      next_cursor: "more",
    },
  );
  render(shell(<ConversationPage />, client));
  expect(screen.queryByText("Stale partial process")).toBeNull();
  expect(screen.getByRole("status", { name: "Loading session" })).toBeTruthy();
});

it("waits for prior run delivery metadata before revealing historical process messages", async () => {
  let release!: (value: unknown) => void;
  bridge.request.mockImplementation((op: string) =>
    op === "listSessionRuns"
      ? new Promise((resolve) => {
          release = resolve;
        })
      : Promise.resolve({ status: 200, headers: {}, data: { items: [] } }),
  );
  const messages = [
    {
      ...call,
      id: "old",
      turn_id: "old-turn",
      invocation_id: null,
      content_blocks: [
        { type: "text", text: "Historical implementation notes" },
      ],
    },
  ];
  render(
    shell(
      <ConversationTimeline
        messages={messages}
        invocations={{}}
        run={running}
        session={{ id: "s1" }}
        activeTools={[]}
      />,
    ),
  );
  expect(screen.queryByText("Historical implementation notes")).toBeNull();
  expect(screen.getByRole("status", { name: "Loading session" })).toBeTruthy();
  await act(async () => {
    release({
      status: 200,
      headers: {},
      data: {
        items: [{ id: "old-run", turn_id: "old-turn", status: "succeeded" }],
      },
    });
  });
  expect(screen.getByText("Historical implementation notes")).toBeTruthy();
});

it("waits for the original reply to render before falling back to an archived copy", async () => {
  let release!: (value: unknown) => void;
  const answer = {
    id: "earlier-answer", role: "assistant", version: 3, status: "completed", session_id: "s1",
    content_digest: "signed", turn_id: "previous", content_blocks: [{ type: "text", text: "Original reply" }],
  };
  bridge.request.mockImplementation(async (op: string) => {
    if (op === "listSessionRuns") return new Promise(resolve => { release = resolve; });
    const data = op === "getSession" ? { id: "s1", active_run_id: "run" }
      : op === "getMessage" ? answer : { items: [] };
    return { status: 200, headers: {}, data };
  });
  const previous = stream.value;
  stream.value = { ...previous, messages: [answer], loaded: true, run: running };
  const client = clientContext({ conversationSource: {
    kind: "message", sessionId: "s1", runId: "prior", generation: 1, id: answer.id, version: 3, digest: "signed",
  } });
  try {
    render(shell(<ConversationPage />, client));
    await waitFor(() => expect(release).toBeTypeOf("function"));
    await act(async () => release({ status: 200, headers: {}, data: { items: [] } }));
    await waitFor(() => expect(screen.getAllByText("Original reply")).toHaveLength(1));
    expect(document.activeElement?.getAttribute("data-message-id")).toBe(answer.id);
    expect(bridge.request.mock.calls.some(([op]) => op === "getMessage")).toBe(false);
  } finally {
    stream.value = previous;
  }
});

it("appends newly published prose after an already visible tool in the same response", () => {
  const view = (messages: RecordValue[]) =>
    shell(<CompactConversationMessages messages={messages} activeTools={[]} />);
  const { rerender } = render(view([call]));
  const tool = screen.getByRole("button", { name: "Tool activity: Read file" });
  rerender(
    view([
      {
        ...call,
        content_blocks: [
          ...(call.content_blocks as RecordValue[]),
          {
            block_id: "prose",
            type: "text",
            text: "The observed result is ready.",
          },
        ],
      },
    ]),
  );
  const prose = screen.getByText("The observed result is ready.");
  expect(
    tool.compareDocumentPosition(prose) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});

it("shows recorded reasoning as a collapsed timeline activity and reveals it on demand", () => {
  const thought = {
    ...call,
    id: "thought",
    status: "streaming",
    content_blocks: [
      {
        block_id: "reason",
        type: "reasoning",
        text: "Compare the actual UI states.",
      },
    ],
  };
  render(
    shell(
      <CompactConversationMessages messages={[thought]} activeTools={[]} />,
    ),
  );
  expect(screen.queryByText("Compare the actual UI states.")).toBeNull();
  const button = screen.getByRole("button", { name: "Thinking..." });
  expect(button.getAttribute("aria-expanded")).toBe("false");
  fireEvent.click(button);
  expect(screen.getByText("Compare the actual UI states.")).toBeTruthy();
});

it("animates a pending tool before dispatch and stops when the result arrives", () => {
  const view = (messages: RecordValue[]) =>
    shell(
      <CompactConversationMessages
        messages={messages}
        activeTools={[]}
        run={running}
        invocations={{ main: { id: "main", status: "running", run_id: "run" } }}
      />,
    );
  const { rerender } = render(view([call]));
  expect(
    screen
      .getByRole("button", { name: "Tool activity: Read file" })
      .querySelector(".activity-loading"),
  ).toBeTruthy();
  rerender(
    view([
      call,
      {
        ...call,
        id: "result",
        role: "tool",
        content_blocks: [
          {
            type: "tool_result",
            tool_call_id: "one",
            tool_name: "read_file",
            data: { status: "succeeded" },
            text: "Read complete",
          },
        ],
      },
    ]),
  );
  expect(
    screen
      .getByRole("button", { name: "Tool activity: Read file" })
      .querySelector(".activity-loading"),
  ).toBeNull();
});

it.each(["cancelled", "failed", "paused", "recovery_required"])(
  "stops pending animations when the run is %s",
  (status) => {
    render(
      shell(
        <CompactConversationMessages
          messages={[{ ...call, status: "streaming" }]}
          activeTools={[]}
          run={{ ...running, status }}
        />,
      ),
    );
    expect(
      screen
        .getByRole("button", { name: "Tool activity: Read file" })
        .querySelector(".activity-loading"),
    ).toBeNull();
  },
);

it("loads durable reasoning only when opened and stops refreshing when closed", async () => {
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      ...call,
      content_blocks: [
        {
          block_id: "reason",
          type: "reasoning",
          text: "Actual provider reasoning.",
        },
      ],
    },
  });
  render(
    shell(
      <CompactConversationMessages
        messages={[
          {
            ...call,
            content_blocks: [{ block_id: "reason", type: "reasoning" }],
          },
        ]}
        activeTools={[]}
      />,
    ),
  );
  expect(bridge.request).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Thinking" }));
  await waitFor(() =>
    expect(screen.getByText("Actual provider reasoning.")).toBeTruthy(),
  );
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "getMessage"),
  ).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "Thinking" }));
  expect(screen.queryByText("Actual provider reasoning.")).toBeNull();
  expect(
    bridge.request.mock.calls.filter(([op]) => op === "getMessage"),
  ).toHaveLength(1);
});

it("does not let a stale dispatch event animate a failed child invocation", () => {
  const event = {
    event_id: "event",
    sequence: 1,
    timestamp: "",
    type: "tool.execution",
    invocation_id: "main",
    run_id: "run",
    generation: 1,
    payload: { tool_name: "read_file", tool_call_id: "one", status: "running" },
  };
  render(
    shell(
      <CompactConversationMessages
        messages={[call]}
        activeTools={[event]}
        run={running}
        invocations={{ main: { id: "main", status: "failed", run_id: "run" } }}
      />,
    ),
  );
  expect(
    screen
      .getByRole("button", { name: "Tool activity: Read file" })
      .querySelector(".activity-loading"),
  ).toBeNull();
});

it("retries a failed complete snapshot without reading a separate partial message page", () => {
  const retry = vi.fn();
  stream.value = {
    ...stream.value,
    loaded: false,
    streamState: "failed",
    retry,
  };
  const client = clientContext({ connected: false });
  client.api.set(
    "getSession",
    { path: { session_id: "s1" } },
    { id: "s1", active_run_id: "run" },
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { items: [] },
  });
  render(shell(<ConversationPage />, client));
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(retry).toHaveBeenCalledExactlyOnceWith();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "listMessages",
    ),
  ).toHaveLength(0);
});
