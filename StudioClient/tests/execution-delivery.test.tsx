// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTranscript } from "../src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../src/preferences";
import type { RecordValue } from "../src/state/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);

afterEach(() => {
  cleanup();
  localStorage.clear();
  sessionStorage.clear();
  vi.resetAllMocks();
});

const user = {
  id: "question",
  role: "user",
  turn_id: "turn",
  content_blocks: [{ type: "text", text: "Build the board." }],
};
const progress = {
  id: "progress",
  role: "assistant",
  turn_id: "turn",
  invocation_id: "main",
  status: "completed",
  content_blocks: [
    { type: "text", text: "The implementation is ready for verification." },
  ],
};
const final = {
  ...progress,
  id: "final",
  content_blocks: [{ type: "text", text: "The verified board is ready." }],
};
const run: RecordValue = {
  id: "run",
  turn_id: "turn",
  status: "succeeded",
  generation: 1,
  elapsed_ms: 65000,
  phases: [
    {
      phase: "response",
      status: "completed",
      generation: 1,
      details: {
        delivery: {
          final_message_id: "final",
          verification_status: "completed",
          files: [
            {
              path: "board/index.html",
              kind: "add",
              before_artifact_id: null,
              after_artifact_id: "after",
            },
          ],
        },
      },
    },
  ],
};

function setup(
  current = run,
  messages: RecordValue[] = [user, progress, final],
  extraInvocations: RecordValue[] = [],
  history: RecordValue[] = [],
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: { items: history },
  });
  const context = clientContext();
  const view = (next: RecordValue, rows = messages) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          messages={rows}
          invocations={[
            { id: "main", run_id: "run", kind: "main_agent" },
            ...extraInvocations,
          ]}
          run={next}
          session={{ id: "session" }}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const mounted = render(view(current));
  return {
    ...mounted,
    update: (next: RecordValue, rows?: RecordValue[]) =>
      mounted.rerender(view(next, rows)),
  };
}

it("folds progress only after authoritative delivery and keeps the final answer and files visible", () => {
  setup();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
  expect(screen.getByText("Build the board.")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(
    screen
      .getByRole("button", { name: "Execution process" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  expect(screen.getByText("board/index.html")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
});

it("shows one delivery without an empty process when an internal report arrives after the final answer", () => {
  setup(run, [
    user,
    progress,
    final,
    {
      ...progress,
      id: "internal-report",
      content_blocks: [
        {
          type: "text",
          text: "Internal receipt evidence.",
          data: { kind: "verification_summary" },
        },
      ],
    },
  ]);
  expect(
    screen.getAllByRole("region", { name: "Changed artifacts" }),
  ).toHaveLength(1);
  expect(
    screen.getAllByRole("button", { name: "Execution process" }),
  ).toHaveLength(1);
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(screen.queryByText("Internal receipt evidence.")).toBeNull();
});

it("retains late readable diagnostics without repeating an already confirmed delivery", () => {
  setup(run, [
    user,
    progress,
    final,
    {
      ...progress,
      id: "late-evidence",
      content_blocks: [
        {
          type: "text",
          text: "Internal receipt evidence.",
          data: { kind: "verification_summary" },
        },
        { type: "text", text: "The saved trace remains available." },
      ],
    },
  ]);
  expect(
    screen.getAllByRole("region", { name: "Changed artifacts" }),
  ).toHaveLength(1);
  const processes = screen.getAllByRole("button", {
    name: "Execution process",
  });
  fireEvent.click(processes[processes.length - 1]);
  expect(screen.getByText("The saved trace remains available.")).toBeTruthy();
  expect(screen.queryByText("Internal receipt evidence.")).toBeNull();
});

it("omits directory-only legacy receipts while retaining files with unavailable previews", () => {
  setup({
    ...run,
    phases: [
      {
        phase: "response",
        status: "completed",
        generation: 1,
        details: {
          delivery: {
            final_message_id: "final",
            files: [
              {
                path: "board",
                kind: "add",
                before_hash: null,
                after_hash: null,
              },
              {
                path: "board/index.html",
                kind: "add",
                after_hash: "sha256:" + "a".repeat(64),
              },
            ],
          },
        },
      },
    ],
  });
  expect(screen.queryByText("board")).toBeNull();
  expect(
    screen.getByRole("button", { name: /board\/index.html/ }),
  ).toBeTruthy();
});

it("keeps progress visible throughout verification even when a response says it is ready", () => {
  setup({ ...run, status: "running" });
  expect(
    screen.queryByRole("region", { name: "Changed artifacts" }),
  ).toBeNull();
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Execution process" }),
  ).toBeNull();
});

it("does not guess a final answer for a succeeded legacy run without a delivery receipt", () => {
  setup({ ...run, phases: [] });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Execution process" }),
  ).toBeNull();
});

it("does not hide progress when the final answer has not arrived or is incomplete", () => {
  setup(run, [user, progress, { ...final, status: "streaming" }]);
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
});

it("preserves manual expansion across event refreshes and starts a resumed generation visibly", () => {
  const view = setup();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  view.update({ ...run, version: 2 });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  view.update({ ...run, status: "running", generation: 2 });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
});

it("keeps answered questions inside their completed task and shows its final directly after the process", () => {
  const answer = {
    ...user,
    id: "answer",
    content_blocks: [
      {
        type: "text",
        text: "Use keyboard controls too.",
        data: { kind: "question_answer", prompt: "Which input methods?" },
      },
    ],
  };
  setup(run, [user, progress, answer, { ...progress, id: "repair" }, final]);
  expect(
    screen.getAllByRole("button", { name: "Execution process" }),
  ).toHaveLength(1);
  expect(screen.queryByText("Use keyboard controls too.")).toBeNull();
  expect(screen.getByText("Build the board.")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  expect(screen.getByText("Which input methods?")).toBeTruthy();
  const answerNode = screen.getByText("Use keyboard controls too.");
  expect(
    answerNode.compareDocumentPosition(
      screen.getByText("The verified board is ready."),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    screen.getAllByText("The implementation is ready for verification."),
  ).toHaveLength(2);
});

it("keeps user task instructions outside the process and labels completion only on the last segment", () => {
  setup(run, [
    user,
    {
      ...progress,
      content_blocks: [
        ...progress.content_blocks,
        { type: "tool_call", tool_name: "read_file", tool_call_id: "read" },
      ],
    },
    {
      ...user,
      id: "steering",
      content_blocks: [{ type: "text", text: "Make the board accessible." }],
    },
    { ...progress, id: "repair" },
    final,
  ]);
  expect(screen.getByText("Make the board accessible.")).toBeTruthy();
  const processes = screen.getAllByRole("button", {
    name: "Execution process",
  });
  expect(processes).toHaveLength(2);
  expect(within(processes[0]).queryByText("Completed")).toBeNull();
  expect(within(processes[0]).queryByText("1m 05s")).toBeNull();
  expect(within(processes[1]).getByText("Completed")).toBeTruthy();
  expect(within(processes[1]).getByText("1m 05s")).toBeTruthy();
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  expect(screen.getByText("Stage update")).toBeTruthy();
  expect(
    screen.getByText("Subsequent instructions continued this task."),
  ).toBeTruthy();
});

it("retains each earlier main-agent update once while keeping its tools folded", () => {
  const first = {
    ...progress,
    content_blocks: [
      { type: "text", text: "The board is implemented; checks are next." },
      { type: "reasoning", text: "Private analysis." },
      {
        type: "tool_call",
        tool_name: "run_validation",
        tool_call_id: "check-board",
        arguments: { argv: ["node", "test.js"] },
      },
    ],
  };
  setup(run, [
    user,
    first,
    {
      ...user,
      id: "steer-1",
      content_blocks: [{ type: "text", text: "Improve keyboard support." }],
    },
    {
      ...progress,
      id: "keyboard-update",
      content_blocks: [
        { type: "text", text: "Keyboard support awaits review." },
      ],
    },
    {
      ...user,
      id: "steer-2",
      content_blocks: [{ type: "text", text: "Also correct the help text." }],
    },
    { ...progress, id: "last-progress" },
    final,
  ]);
  expect(screen.getAllByText("Stage update")).toHaveLength(2);
  const firstUpdate = screen.getByText(
    "The board is implemented; checks are next.",
  );
  const secondUpdate = screen.getByText("Keyboard support awaits review.");
  expect(
    firstUpdate.compareDocumentPosition(
      screen.getByText("Improve keyboard support."),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    secondUpdate.compareDocumentPosition(
      screen.getByText("Also correct the help text."),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(screen.getAllByText("The verified board is ready.")).toHaveLength(1);
  expect(screen.queryByText("Private analysis.")).toBeNull();
  const processes = screen.getAllByRole("button", {
    name: "Execution process",
  });
  expect(processes).toHaveLength(2);
  fireEvent.click(processes[0]);
  expect(
    screen.getAllByText("The board is implemented; checks are next."),
  ).toHaveLength(1);
  expect(
    screen.getByRole("button", { name: /Validate fixed snapshot/ }),
  ).toBeTruthy();
});

it("explains a tools-only continuation without inventing an earlier result", () => {
  setup(
    run,
    [
      user,
      {
        ...progress,
        content_blocks: [
          { type: "tool_call", tool_name: "read_file", tool_call_id: "read" },
          {
            type: "text",
            text: "Internal evidence.",
            data: { kind: "verification_summary" },
          },
        ],
      },
      {
        ...user,
        id: "steer",
        content_blocks: [{ type: "text", text: "Keep the same controls." }],
      },
      final,
    ],
    [
      {
        id: "child",
        run_id: "run",
        parent_id: "main",
        kind: "subagent",
        title: "Board review",
        status: "succeeded",
        structured_result: { user_answer: "Board behavior passed." },
      },
    ],
  );
  expect(
    screen.getByText(
      "This stage continued with your next instruction without a separate final answer.",
    ),
  ).toBeTruthy();
  expect(screen.queryByText("Internal evidence.")).toBeNull();
  expect(screen.queryByText("Stage update")).toBeNull();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(
    within(
      screen.getByRole("button", { name: "Execution process" }),
    ).queryByText("Completed"),
  ).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Open agent output: Board review" }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  expect(
    screen.getByRole("button", { name: "Open agent output: Board review" }),
  ).toBeTruthy();
});

it.each(["running", "waiting_input", "failed"])(
  "keeps answered questions visible for a %s run without final delivery",
  (status) => {
    setup({ ...run, status, phases: [] }, [
      user,
      progress,
      {
        ...user,
        id: "answer",
        content_blocks: [
          {
            type: "text",
            text: "Use keyboard controls too.",
            data: { kind: "question_answer", prompt: "Which input methods?" },
          },
        ],
      },
    ]);
    expect(screen.getByText("Which input methods?")).toBeTruthy();
    expect(screen.getByText("Use keyboard controls too.")).toBeTruthy();
  },
);

it("does not fold an answered question whose run ownership is unknown", () => {
  setup(run, [
    user,
    progress,
    {
      ...user,
      id: "unowned-answer",
      turn_id: "other-turn",
      content_blocks: [
        {
          type: "text",
          text: "Keep my answer visible.",
          data: { kind: "question_answer", prompt: "Another task question?" },
        },
      ],
    },
    final,
  ]);
  expect(screen.getByText("Keep my answer visible.")).toBeTruthy();
});

it("does not use an earlier final answer to fold a later question answer", () => {
  setup(run, [
    user,
    progress,
    final,
    {
      ...user,
      id: "later-answer",
      content_blocks: [
        {
          type: "text",
          text: "An answer after delivery.",
          data: { kind: "question_answer", prompt: "A later question?" },
        },
      ],
    },
  ]);
  expect(screen.getByText("An answer after delivery.")).toBeTruthy();
});

it("does not use a prior generation's delivery receipt to fold a resumed task", () => {
  setup({ ...run, generation: 2 });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
});

it("keeps technical child-agent activity inside the completed process with a readable result", () => {
  setup(
    run,
    [user, progress, final],
    [
      {
        id: "child",
        run_id: "run",
        parent_id: "main",
        kind: "subagent",
        title: "Keyboard review",
        status: "succeeded",
        structured_result: { user_answer: "Keyboard navigation passed." },
      },
    ],
  );
  expect(
    screen.queryByRole("button", {
      name: "Open agent output: Keyboard review",
    }),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  fireEvent.click(
    screen.getByRole("button", { name: "Open agent output: Keyboard review" }),
  );
  expect(screen.getByText("Keyboard navigation passed.")).toBeTruthy();
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "listRunOperations",
    ),
  ).toBe(false);
});

it("opens immutable file snapshots on demand instead of reading the current workspace", async () => {
  setup();
  bridge.request.mockImplementation(async (operation) => ({
    status: 200,
    headers: {},
    data: operation === "getArtifact" ? { byte_length: 30 } : { items: [] },
    ...(operation === "getArtifactContent"
      ? { body_base64: btoa("<main>Recorded board</main>") }
      : {}),
  }));
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "getArtifactContent",
    ),
  ).toBe(false);
  fireEvent.click(screen.getByRole("button", { name: /board\/index.html/ }));
  expect(await screen.findByText("<main>Recorded board</main>")).toBeTruthy();
  expect(
    screen.getByRole("dialog", { name: "Recorded file change" }),
  ).toBeTruthy();
  expect(
    bridge.request.mock.calls.filter(
      ([operation]) => operation === "getArtifactContent",
    ),
  ).toHaveLength(1);
  fireEvent.keyDown(document, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

it("keeps a failed run's saved work recoverable without presenting a final delivery", () => {
  setup({
    ...run,
    status: "failed",
    reason: "The model request timed out.",
    phases: [],
  });
  expect(screen.queryByText("Changed artifacts")).toBeNull();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
});

it("does not fold another invocation merely because it shares the user turn", () => {
  const unrelated = {
    ...progress,
    id: "unrelated",
    invocation_id: "other",
    content_blocks: [
      { type: "text", text: "Another execution is still running." },
    ],
  };
  setup(
    run,
    [user, progress, unrelated, final],
    [
      {
        id: "other",
        run_id: "different-run",
        kind: "main_agent",
        status: "running",
      },
    ],
  );
  expect(screen.getByText("Another execution is still running.")).toBeTruthy();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
});

it("automatically folds at completion and leaves waiting-for-input progress visible", () => {
  const view = setup({ ...run, status: "waiting_input", phases: [] });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  view.update(run);
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
});

it("keeps progress visible while a paused graph is still awaiting its child agents", () => {
  setup({ ...run, status: "paused", awaiting_children: true });
  expect(
    screen.getByText("The implementation is ready for verification."),
  ).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Execution process" }),
  ).toBeNull();
});

it("keeps each confirmed delivery visible when a later generation finishes", () => {
  const earlier = {
    ...final,
    id: "earlier",
    content_blocks: [{ type: "text", text: "First task result." }],
  };
  setup(
    {
      ...run,
      generation: 2,
      phases: [
        {
          phase: "response",
          status: "completed",
          generation: 1,
          details: { delivery: { final_message_id: "earlier", files: [] } },
        },
        {
          phase: "response",
          status: "completed",
          generation: 2,
          details: { delivery: { final_message_id: "final", files: [] } },
        },
      ],
    },
    [
      user,
      progress,
      earlier,
      {
        ...user,
        id: "next",
        content_blocks: [{ type: "text", text: "Improve the board." }],
      },
      { ...progress, id: "progress2" },
      final,
    ],
  );
  expect(screen.getByText("First task result.")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
});

it("shows both task finals and file lists after loading a previous run", async () => {
  const next = {
    ...run,
    id: "run-2",
    turn_id: "turn-2",
    phases: [
      {
        phase: "response",
        status: "completed",
        generation: 1,
        details: {
          delivery: {
            final_message_id: "second-final",
            files: [
              {
                path: "second.js",
                kind: "add",
                after_artifact_id: "second-file",
                added_lines: 2,
                deleted_lines: 0,
              },
            ],
          },
        },
      },
    ],
  };
  setup(
    next,
    [
      user,
      progress,
      final,
      { ...user, id: "second-user", turn_id: "turn-2" },
      {
        ...final,
        id: "second-final",
        turn_id: "turn-2",
        invocation_id: "main-2",
        content_blocks: [{ type: "text", text: "Second task delivered." }],
      },
    ],
    [{ id: "main-2", run_id: "run-2", kind: "main_agent" }],
    [run],
  );
  expect(await screen.findByText("board/index.html")).toBeTruthy();
  expect(screen.getByText("second.js")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(screen.getByText("Second task delivered.")).toBeTruthy();
});

it("shows three file deltas initially and expands and collapses the complete file list", () => {
  setup({
    ...run,
    phases: [
      {
        phase: "response",
        status: "completed",
        generation: 1,
        details: {
          delivery: {
            final_message_id: "final",
            files: Array.from({ length: 5 }, (_, index) => ({
              path: `board/file-${index}.js`,
              kind: index ? "modify" : "add",
              after_artifact_id: `after-${index}`,
              added_lines: index + 10,
              deleted_lines: index,
            })),
          },
        },
      },
    ],
  });
  const files = screen.getByRole("region", { name: "Changed artifacts" });
  expect(within(files).getAllByRole("listitem")).toHaveLength(3);
  expect(within(files).getByText("+10")).toBeTruthy();
  expect(within(files).getByText("-0")).toBeTruthy();
  expect(within(files).queryByText("Added")).toBeNull();
  expect(within(files).queryByText("Modified")).toBeNull();
  expect(within(files).queryByText("board/file-4.js")).toBeNull();
  fireEvent.click(
    within(files).getByRole("button", { name: "Show 2 more files" }),
  );
  expect(within(files).getAllByRole("listitem")).toHaveLength(5);
  fireEvent.click(
    within(files).getByRole("button", { name: "Show fewer files" }),
  );
  expect(within(files).getAllByRole("listitem")).toHaveLength(3);
});
