// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import {
  SessionTranscript as ConversationTranscript,
  selectSessionAgent,
} from "./session-agent-helpers";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../../packages/desktop-bridge/channel-client", () => bridge);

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
const steering = {
  ...user,
  id: "steering",
  source_ids: ["input_guidance"],
  content_blocks: [{ type: "text", text: "Make the board accessible." }],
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
  const onOpenChange = vi.fn();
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
          onOpenChange={onOpenChange}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const mounted = render(view(current));
  return {
    ...mounted,
    onOpenChange,
    openAction: context.openAction,
    update: (next: RecordValue, rows?: RecordValue[]) =>
      mounted.rerender(view(next, rows)),
  };
}

it("keeps a received workspace instruction addressable in the finished conversation", () => {
  const instruction = {
    ...user, id: "instruction", role: "coordinator", agent_name: "HyperAgent",
    version: 2, content_digest: "source-digest",
    content_blocks: [{type: "text", text: "Inspect the billing receipt."}],
  };
  setup(run, [user, instruction, progress, final]);
  const node = screen.getByText("Inspect the billing receipt.").closest("[data-message-id]");
  expect(node?.getAttribute("data-message-id")).toBe("instruction");
  expect(node?.getAttribute("data-message-role")).toBe("coordinator");
  expect(node?.closest("[hidden]")).toBeNull();
});

it("keeps the original addressed user passage visible after a managed run finishes", () => {
  const original = String.raw`Also check C:\repo\.ledger\invoice_04.txt.`;
  const followup = {
    ...steering,
    source_ids: ["input_guidance", "hinput_origin"],
    content_blocks: [{ type: "text", text: original, data: {
      kind: "coordination_source_excerpt", input_id: "hinput_origin", revision: 2,
      start_offset: 0, end_offset: original.length,
    } }],
  };
  setup(run, [user, progress, followup, final]);
  const node = screen.getByText(original).closest("[data-message-id]");
  expect(node?.getAttribute("data-message-role")).toBe("user");
  expect(node?.getAttribute("data-message-id")).toBe("steering");
  expect(node?.closest("[hidden]")).toBeNull();
});

it("keeps retry records inside the completed process while leaving only the final answer outside", () => {
  const retry = {
    ...progress,
    id: "retry",
    role: "system",
    content_blocks: [
      {
        type: "text",
        data: {
          kind: "model_retry",
          request_id: "request",
          retry_attempt: 2,
          max_retries: 5,
          reason: "timeout",
        },
      },
    ],
  };
  setup(run, [user, progress, retry, final]);
  expect(screen.queryByText(/retry scheduled/)).toBeNull();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  expect(
    screen.getByText("Service request timed out, retry scheduled (2/5)"),
  ).toBeTruthy();
  expect(screen.queryByRole("status", { name: "Run activity" })).toBeNull();
});

it("keeps incomplete verification in the final answer without a separate banner or completed claim", () => {
  const current = {
    ...run,
    phases: [
      {
        phase: "response",
        status: "completed",
        generation: 1,
        details: {
          delivery: {
            final_message_id: "final",
            verification_status: "incomplete",
          },
        },
      },
    ],
  };
  const answer =
    "The board is saved. Verification remains incomplete: touch input is unverified.";
  setup(current, [
    user,
    progress,
    {
      ...final,
      session_id: "session",
      content_blocks: [{ type: "text", text: answer }],
    },
  ]);
  expect(screen.getByText(answer).closest("article")).not.toBeNull();
  expect(screen.queryByRole("region", { name: "Changed artifacts" })).toBeNull();
  expect(screen.getByRole("button", { name: "Fork from message" })).toBeTruthy();
  expect(screen.queryByText("Verification incomplete")).toBeNull();
  expect(screen.queryByRole("note")).toBeNull();
  expect(
    within(
      screen.getByRole("button", { name: "Execution process" }),
    ).queryByText("Completed"),
  ).toBeNull();
});

it("folds applied steering and the agent's interpretation into the same completed task", () => {
  setup(run, [
    user,
    progress,
    steering,
    {
      ...progress,
      id: "interpretation",
      content_blocks: [
        {
          type: "text",
          text: "I will revise the controls for keyboard access.",
        },
      ],
    },
    {
      ...steering,
      id: "second-steering",
      source_ids: ["input_second"],
      content_blocks: [
        { type: "text", text: "Also preserve the saved scores." },
      ],
    },
    final,
  ]);
  expect(screen.getByText("Build the board.")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(screen.queryByText("Make the board accessible.")).toBeNull();
  expect(screen.queryByText("Also preserve the saved scores.")).toBeNull();
  expect(screen.queryByText("Stage update")).toBeNull();
  const process = screen.getByRole("button", { name: "Execution process" });
  fireEvent.click(process);
  expect(screen.getByText("Make the board accessible.")).toBeTruthy();
  expect(screen.getByText("Also preserve the saved scores.")).toBeTruthy();
  expect(
    screen.getByText("I will revise the controls for keyboard access."),
  ).toBeTruthy();
  expect(screen.queryByRole("status", { name: "Steering receipt" })).toBeNull();
});

it("does not fabricate an agent answer when steering is only saved or applied", () => {
  setup({ ...run, status: "running", phases: [] }, [user, progress, steering]);
  expect(screen.getByText("Make the board accessible.")).toBeTruthy();
  expect(screen.queryByRole("status", { name: "Steering receipt" })).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Execution process" }),
  ).toBeNull();
});

it("explains only current evidence gaps without repeating the same issue or old reviews", () => {
  const verify = (generation: number, issues: string[]) => ({
    phase: "verify", status: "failed", generation,
    details: { reports: { acceptance: { report: { status: "blocked", acceptance_items: [
      { status: "passed" }, { status: "blocked", issues }, { status: "blocked", issues },
    ] } } } },
  });
  setup({ ...run, status: "failed", phases: [
    verify(1, ["launch"]), verify(2, ["duplicate"]),
    { phase: "response", status: "completed", generation: 1,
      details: { delivery: { final_message_id: "final" }, verification: "blocked" } },
  ] });
  const summary = screen.getByText("Verification did not establish all requirements.").closest("summary")!;
  expect(summary.textContent).toContain("1/3");
  fireEvent.click(summary);
  expect(screen.getAllByText("The checks need more recorded CLI launches.")).toHaveLength(1);
  expect(screen.queryByText("Separate requirements need distinct test assertions.")).toBeNull();
});

it("explains the remaining verification gap inside the current delivery disclosure", () => {
  const evidence = "The identity check shares a method with failure recovery.";
  const verify = (generation: number, message: string) => ({
    phase: "verify", status: "failed", generation,
    details: { reports: { acceptance: { report: { status: "blocked", acceptance_items: [
      { status: "passed", evidence: "Unrelated success." },
      { status: "blocked", coverage_id: "entity_identity", evidence: message },
    ] } } } },
  });
  setup({ ...run, status: "failed", phases: [
    verify(1, evidence), verify(2, "Old review."),
    { phase: "response", status: "completed", generation: 1,
      details: { delivery: { final_message_id: "final" }, verification: "blocked" } },
  ] });
  const summary = screen.getByText("Verification did not establish all requirements.").closest("summary")!;
  fireEvent.click(summary);
  const detail = within(summary.closest("details")!);
  expect(detail.getByText(evidence)).toBeTruthy();
  expect(detail.queryByText("Unrelated success.")).toBeNull();
  expect(detail.queryByText("Old review.")).toBeNull();
});

it.each(["failed", "blocked"])("keeps a native answer visible when verification is %s", (verification) => {
  const current = {
    ...run, status: "failed", reason: "Verification did not establish all requirements.",
    phases: [
      { phase: "verify", status: "failed", generation: 1, details: {} },
      { phase: "response", status: "completed", generation: 1,
        details: { delivery: { final_message_id: "final", files: [{ path: "index.html", after_hash: "sha" }] },
          verification } },
    ],
  };
  setup(current);
  const article = screen.getByText("The verified board is ready.").closest("article")!;
  expect(article.querySelector(".delivered-files")).toBeTruthy();
  expect(article.textContent).toContain(verification === "blocked"
    ? "Verification did not establish all requirements."
    : "Verification found unresolved defects.");
  expect(screen.queryByText("Run failed")).toBeNull();
  expect(screen.queryByText("Completed")).toBeNull();
});

it("identifies a recoverable run in the execution summary", () => {
  setup({ ...run, status: "recovery_required", phases: [] }, [user, progress]);
  const process = screen.getByRole("button", { name: "Execution process" });
  expect(within(process).getByText("Recovery required")).toBeTruthy();
  expect(within(process).queryByText("Run failed")).toBeNull();
});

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

it("keeps an unclassified user instruction visible instead of guessing it is steering", () => {
  setup(run, [
    user,
    progress,
    {
      ...user,
      id: "unclassified",
      content_blocks: [{ type: "text", text: "Another instruction." }],
    },
    { ...progress, id: "later" },
    final,
  ]);
  expect(screen.getByText("Another instruction.")).toBeTruthy();
  expect(
    screen.getAllByRole("button", { name: "Execution process" }),
  ).toHaveLength(2);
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

it("does not fold an answered question whose run ownership is unknown", async () => {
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
  expect(await screen.findByText("Keep my answer visible.")).toBeTruthy();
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

it("keeps just one fork after the delivered files when a resumed turn splits the prior reply", () => {
  setup({ ...run, status: "running", generation: 2 }, [
    user,
    {
      ...final,
      session_id: "session",
      content_blocks: [
        { type: "text", text: "The save succeeded." },
        { type: "reasoning", text: "Check verification." },
        ...final.content_blocks,
      ],
    },
    { ...user, id: "follow-up", content_blocks: [{ type: "text", text: "Continue the task." }] },
  ]);
  expect(screen.getByText("The save succeeded.")).toBeTruthy();
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  const files = screen.getByRole("region", { name: "Changed artifacts" });
  const fork = screen.getByRole("button", { name: "Fork from message" });
  expect(files.compareDocumentPosition(fork) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const followUp = screen.getByText("Continue the task.");
  expect(fork.compareDocumentPosition(followUp) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it("opens a readable child result from the agent list while the completed process stays folded", () => {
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
    screen
      .getByRole("button", { name: "Execution process" })
      .getAttribute("aria-expanded"),
  ).toBe("false");
  selectSessionAgent("Keyboard review");
  expect(screen.getByText("Keyboard navigation passed.")).toBeTruthy();
  expect(
    bridge.request.mock.calls.some(
      ([operation]) => operation === "listRunOperations",
    ),
  ).toBe(false);
});

it("opens the clicked delivery and file in Changes without opening a snapshot dialog", () => {
  const { onOpenChange } = setup();
  fireEvent.click(screen.getByRole("button", { name: /board\/index.html/ }));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(onOpenChange).toHaveBeenCalledWith({
    runId: "run",
    messageId: "final",
    path: "board/index.html",
    files: [
      expect.objectContaining({
        path: "board/index.html",
        after_artifact_id: "after",
      }),
    ],
  });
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

it("groups each task's files below its final answer and before its own fork action", async () => {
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
  const { onOpenChange, openAction } = setup(
    next,
    [
      user,
      progress,
      { ...final, session_id: "session", version: 3 },
      { ...user, id: "second-user", turn_id: "turn-2" },
      {
        ...final,
        id: "second-final",
        session_id: "session",
        version: 7,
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
  expect(screen.getAllByRole("region", { name: "Changed artifacts" })).toHaveLength(2);
  for (const [messageId, version, runId, answer, path] of [
    ["final", 3, "run", "The verified board is ready.", "board/index.html"],
    ["second-final", 7, "run-2", "Second task delivered.", "second.js"],
  ] as const) {
    const text = screen.getByText(answer);
    const message = within(text.closest("article")!);
    const files = message.getByRole("region", { name: "Changed artifacts" });
    const fork = message.getByRole("button", { name: "Fork from message" });
    expect(text.compareDocumentPosition(files) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(files.compareDocumentPosition(fork) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(within(files).getAllByRole("listitem")).toHaveLength(1);
    fireEvent.click(within(files).getByText(path));
    expect(onOpenChange).toHaveBeenLastCalledWith({
      runId, messageId, path, files: [expect.objectContaining({ path })],
    });
    fireEvent.click(fork);
    expect(openAction).toHaveBeenLastCalledWith({
      operation: "previewFork",
      options: { path: { session_id: "session" } },
      initial: { message_id: messageId, expected_message_version: version },
    });
  }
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

it("folds the final model's reasoning into the execution process while preserving its answer", () => {
  setup(run, [
    user,
    progress,
    {
      ...final,
      content_blocks: [
        {
          block_id: "final-reason",
          type: "reasoning",
          text: "Check the accepted delivery evidence.",
        },
        ...final.content_blocks,
      ],
    },
  ]);
  expect(screen.getByText("The verified board is ready.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Thinking" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Execution process" }));
  const thought = screen.getByRole("button", { name: "Thinking" });
  fireEvent.click(thought);
  expect(
    screen.getByText("Check the accepted delivery evidence."),
  ).toBeTruthy();
});
