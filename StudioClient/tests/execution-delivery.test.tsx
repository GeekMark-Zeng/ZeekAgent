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

it("retains user answers and their order outside the folded execution segments", () => {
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
  expect(screen.getByText("Which input methods?")).toBeTruthy();
  const answerNode = screen.getByText("Use keyboard controls too.");
  expect(
    answerNode.compareDocumentPosition(
      screen.getByText("The verified board is ready."),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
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

it("keeps a recorded verification result visible without duplicating its historical projection", () => {
  const result = {
    id: "round-result",
    role: "assistant",
    turn_id: "turn",
    status: "completed",
    content_blocks: [
      {
        type: "text",
        text: "Saved progress.",
        data: {
          kind: "verification_round_result",
          run_id: "run",
          question_id: "decision",
          checks: [
            {
              name: "browser",
              status: "blocked",
              answer: "A real browser check remains unavailable.",
            },
          ],
        },
      },
    ],
  };
  const answer = {
    ...user,
    id: "finish",
    content_blocks: [
      {
        type: "text",
        text: "Finish with the recorded limitations",
        data: {
          kind: "question_answer",
          decision_kind: "verification_incomplete",
          question_id: "decision",
          prompt: "Finish?",
        },
      },
    ],
  };
  setup(run, [user, progress, result, answer, final]);
  expect(
    screen.getAllByRole("region", {
      name: "Round result: verification incomplete",
    }),
  ).toHaveLength(1);
  expect(
    screen.getByText("A real browser check remains unavailable."),
  ).toBeTruthy();
  expect(
    screen.queryByText("The implementation is ready for verification."),
  ).toBeNull();
});

it("retains the verification stop result before a historical finish answer", () => {
  const answer = {
    ...user,
    id: "finish",
    content_blocks: [
      {
        type: "text",
        text: "Finish with the recorded limitations",
        data: {
          kind: "question_answer",
          question_id: "blocked-question",
          decision_kind: "verification_incomplete",
          prompt: "A browser check remains unavailable.",
        },
      },
    ],
  };
  setup(run, [user, progress, answer, final]);
  const result = screen.getByRole("region", {
    name: "Round result: verification incomplete",
  });
  expect(
    within(result).getByText(
      "Changes are saved, but required verification is incomplete.",
    ),
  ).toBeTruthy();
  expect(
    result.compareDocumentPosition(
      screen.getByText("Finish with the recorded limitations"),
    ) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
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
