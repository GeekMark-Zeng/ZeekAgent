// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConversationTranscript } from "../src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../src/preferences";
import { ClientTestContext, clientContext } from "./client-test-context";

const bridge = vi.hoisted(() => ({ request: vi.fn() }));
vi.mock("../src/bridge/channel-client", () => bridge);
afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.resetAllMocks();
});

it("keeps a completed plan and runtime with their turn when a later run adds output", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  const planRun = {
    id: "plan",
    turn_id: "plan-turn",
    status: "succeeded",
    elapsed_ms: 65000,
    generation: 1,
    created_at: "2026-10-10T12:00:00Z",
    phases: [{ phase: "plan", status: "completed", generation: 1 }],
  };
  const buildRun = {
    id: "build",
    turn_id: "build-turn",
    status: "running",
    generation: 1,
  };
  bridge.request.mockImplementation(async (operation, options) => ({
    status: 200,
    headers: {},
    data: {
      items:
        operation === "listTurnRuns"
          ? [options.path.turn_id === "plan-turn" ? planRun : buildRun]
          : operation === "listRunOperations"
            ? [
                {
                  status: "succeeded",
                  result: {
                    status: "succeeded",
                    path: ".plan/game.md",
                    after_file_artifact_id: "artifact",
                  },
                },
              ]
            : [],
    },
  }));
  const messages = [
    {
      id: "plan-answer",
      turn_id: "plan-turn",
      role: "assistant",
      content_blocks: [{ type: "text", text: "Plan is ready." }],
    },
    {
      id: "build-answer",
      turn_id: "build-turn",
      role: "assistant",
      content_blocks: [{ type: "text", text: "Writing the game." }],
    },
  ];
  const view = (key: string) => (
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          key={key}
          messages={messages}
          invocations={[]}
          run={buildRun}
          session={{ id: "s1", active_run_id: "build" }}
          onRun={vi.fn()}
        />
      </ClientTestContext>
    </PreferencesProvider>
  );
  const { rerender } = render(view("first"));
  const assertOrder = async () => {
    await screen.findByText("Saved plan");
    const plan = screen.getByRole("region", { name: "Plan outcome" });
    const summary = screen.getByLabelText("Completed runtime");
    const build = screen.getByText("Writing the game.");
    expect(
      screen.getByText("Plan is ready.").compareDocumentPosition(plan) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      plan.compareDocumentPosition(build) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(summary.textContent).toContain("1m 05s");
    expect(
      summary.compareDocumentPosition(build) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(
      screen.queryByRole("button", { name: "Build this plan" }),
    ).toBeNull();
  };
  await assertOrder();
  rerender(view("reload"));
  await assertOrder();
});

it("anchors an automatic plan before execution messages in the same run", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      items: [
        {
          status: "succeeded",
          result: {
            status: "succeeded",
            path: ".plan/game.md",
            after_file_artifact_id: "artifact",
          },
        },
      ],
    },
  });
  const run = {
    id: "auto",
    turn_id: "turn",
    status: "running",
    generation: 1,
    phases: [
      {
        phase: "plan",
        status: "completed",
        generation: 1,
        details: { completed_at: "2026-10-10T12:01:00Z" },
      },
    ],
  };
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          run={run}
          invocations={[]}
          session={{ id: "s1", active_run_id: "auto" }}
          onRun={vi.fn()}
          messages={[
            {
              id: "plan",
              turn_id: "turn",
              role: "assistant",
              created_at: "2026-10-10T12:00:30Z",
              content_blocks: [{ type: "text", text: "The plan." }],
            },
            {
              id: "execution",
              turn_id: "turn",
              role: "assistant",
              created_at: "2026-10-10T12:02:00Z",
              content_blocks: [{ type: "text", text: "Implementation." }],
            },
          ]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await waitFor(() =>
    expect(
      screen
        .getByRole("region", { name: "Plan outcome" })
        .compareDocumentPosition(screen.getByText("Implementation.")) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy(),
  );
});

it("uses saved plan tool output to anchor older runs without phase timestamps", async () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const context = clientContext();
  bridge.request.mockResolvedValue({
    status: 200,
    headers: {},
    data: {
      items: [
        {
          status: "succeeded",
          result: {
            status: "succeeded",
            path: ".plan/game.md",
            after_file_artifact_id: "artifact",
          },
        },
      ],
    },
  });
  const run = {
    id: "legacy",
    turn_id: "turn",
    status: "running",
    generation: 1,
    phases: [{ phase: "plan", status: "completed", generation: 1 }],
  };
  render(
    <PreferencesProvider>
      <ClientTestContext value={context}>
        <ConversationTranscript
          run={run}
          invocations={[]}
          session={{ id: "s1" }}
          onRun={vi.fn()}
          messages={[
            {
              id: "call",
              turn_id: "turn",
              role: "assistant",
              content_blocks: [
                {
                  type: "tool_call",
                  tool_name: "write_file",
                  tool_call_id: "plan-write",
                  data: { path: ".plan/game.md" },
                },
              ],
            },
            {
              id: "result",
              turn_id: "turn",
              role: "tool",
              content_blocks: [
                {
                  type: "tool_result",
                  tool_name: "write_file",
                  tool_call_id: "plan-write",
                  data: { status: "succeeded" },
                },
              ],
            },
            {
              id: "summary",
              turn_id: "turn",
              role: "assistant",
              content_blocks: [{ type: "text", text: "Planning complete." }],
            },
            {
              id: "implementation",
              turn_id: "turn",
              role: "assistant",
              content_blocks: [
                { type: "text", text: "Creating the game now." },
                {
                  type: "tool_call",
                  tool_name: "write_file",
                  data: { path: "game.py" },
                },
              ],
            },
          ]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  await screen.findByText("Saved plan");
  const plan = screen.getByRole("region", { name: "Plan outcome" });
  expect(
    screen.getByText("Planning complete.").compareDocumentPosition(plan) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(
    plan.compareDocumentPosition(screen.getByText("Creating the game now.")) &
      Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
});
