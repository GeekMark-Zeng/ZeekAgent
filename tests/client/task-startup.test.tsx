// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { ConversationTranscript } from "../../apps/studio/src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";
import type { RecordValue } from "../../packages/client-core/records";

vi.mock("../../packages/desktop-bridge/channel-client", () => ({ request: vi.fn() }));

afterEach(() => {
  cleanup();
  localStorage.clear();
});

const input = {
  id: "input",
  turn_id: "turn",
  role: "user",
  content_blocks: [{ type: "text", text: "Build the project" }],
};
const owner = { id: "main", run_id: "run", status: "running" };

function setup(
  run: RecordValue,
  messages = [input] as RecordValue[],
  streamState = "live",
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const client = clientContext();
  const base = { id: "run", turn_id: "turn", generation: 1, status: "running" };
  const component = (
    nextRun: RecordValue,
    rows: RecordValue[],
    connection: string,
  ) => (
    <PreferencesProvider>
      <ClientTestContext value={client}>
        <ConversationTranscript
          run={{ ...base, ...nextRun }}
          messages={rows}
          invocations={[owner]}
          session={{}}
          onRun={vi.fn()}
          activeTools={[]}
          streamState={connection}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const view = render(component(run, messages, streamState));
  return (nextRun = run, rows = messages, connection = streamState) =>
    view.rerender(component(nextRun, rows, connection));
}

it.each([
  [{ status: "queued" }, "Queued for execution..."],
  [{}, "Preparing task..."],
  [
    { phases: [{ phase: "context", generation: 1, status: "started" }] },
    "Preparing task context...",
  ],
  [
    { phases: [{ phase: "intent", generation: 1, status: "started" }] },
    "Analyzing task requirements...",
  ],
  [
    {
      phases: [
        { phase: "intent", generation: 1, status: "started" },
        { phase: "context", generation: 1, status: "completed" },
      ],
    },
    "Analyzing task requirements...",
  ],
  [
    { phases: [{ phase: "execute", generation: 1, status: "started" }] },
    "Preparing the first execution step...",
  ],
])(
  "shows the observed startup stage before any Agent output: %j",
  (run, label) => {
    setup(run);
    expect(
      screen.getByRole("status", { name: "Run activity" }).textContent,
    ).toBe(label);
    expect(screen.queryByText("Thinking...")).toBeNull();
  },
);

it("replaces startup feedback with the first real thinking activity", () => {
  const update = setup({});
  update({}, [
    input,
    {
      id: "thinking",
      turn_id: "turn",
      role: "assistant",
      invocation_id: "main",
      status: "streaming",
      content_blocks: [{ block_id: "thought", type: "reasoning", text: null }],
    },
  ]);
  expect(screen.queryByRole("status", { name: "Run activity" })).toBeNull();
  expect(screen.getByRole("button", { name: "Thinking..." })).toBeTruthy();
});

it("shows temporary running feedback again after a completed stage answer", () => {
  setup({}, [
    input,
    {
      id: "progress",
      turn_id: "turn",
      role: "assistant",
      invocation_id: "main",
      status: "completed",
      content_blocks: [{ type: "text", text: "The initial checks passed." }],
    },
  ]);
  expect(screen.getByRole("status", { name: "Run activity" }).textContent).toBe(
    "Running...",
  );
});

it.each([
  "paused",
  "waiting_input",
  "waiting_approval",
  "cancelling",
  "failed",
  "succeeded",
  "cancelled",
])("does not leave a startup animation when the run becomes %s", (status) => {
  const update = setup({});
  update({ status });
  expect(screen.queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("does not mistake old task output or an old generation for current startup progress", () => {
  setup(
    {
      phases: [{ phase: "intent", generation: 1, status: "started" }],
      generation: 2,
    },
    [
      input,
      {
        id: "old",
        turn_id: "old-turn",
        role: "assistant",
        invocation_id: "main",
        content_blocks: [{ type: "text", text: "Previous task result" }],
      },
    ],
  );
  expect(screen.getByRole("status", { name: "Run activity" }).textContent).toBe(
    "Preparing task...",
  );
});

it("shows a connection recovery message instead of pretending that the Agent is thinking", () => {
  setup({}, [input], "reconnecting");
  expect(screen.getByRole("status", { name: "Run activity" }).textContent).toBe(
    "Reconnecting to run updates",
  );
  expect(screen.queryByText("Thinking...")).toBeNull();
});
