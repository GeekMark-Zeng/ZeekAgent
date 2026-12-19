// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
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
  vi.resetAllMocks();
});

const answer =
  "The code review is finished. Browser behavior still needs a real browser check.";
const report = {
  status: "blocked",
  summary: "Missing browser receipt process-123.",
  findings: [],
  process_ids: ["process-123"],
  user_answer: answer,
};

function setup(
  overrides: RecordValue = {},
  taskOverrides: RecordValue = {},
  extraMessages: RecordValue[] = [],
) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  const invocation = {
    id: "child",
    run_id: "run",
    kind: "subagent",
    status: "succeeded",
    title: "Review controls",
    structured_result: report,
    ...overrides,
  };
  const task = {
    id: "task",
    invocation_id: "child",
    status: "succeeded",
    managed_by: "verification",
    contract: { purpose: "verification" },
    result: { structured_result: report },
    ...taskOverrides,
  };
  const view = render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ConversationTranscript
          run={{ id: "run", status: "running" }}
          invocations={[invocation]}
          tasks={[task]}
          messages={[
            ...extraMessages,
            {
              id: "report",
              invocation_id: "child",
              role: "assistant",
              status: "completed",
              content_blocks: [{ type: "text", text: JSON.stringify(report) }],
            },
          ]}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  selectSessionAgent("Review controls");
  return view;
}

it("shows the human answer and check outcome without exposing a machine information view", () => {
  const { container } = setup();
  expect(screen.getByText(answer)).toBeTruthy();
  expect(screen.getByText("Execution finished")).toBeTruthy();
  expect(screen.getByText("Check blocked")).toBeTruthy();
  expect(screen.queryByText(/process-123/)).toBeNull();
  expect(container.querySelector(".agent-error, .activity-loading")).toBeNull();
  expect(screen.queryByRole("tab", { name: "Agent information" })).toBeNull();
  expect(
    screen.queryByRole("tablist", { name: "Agent output channels" }),
  ).toBeNull();
});

it("explains historical task results from recorded facts without inventing a model answer", () => {
  const { user_answer: _, ...legacy } = report;
  setup(
    { structured_result: legacy },
    { result: { structured_result: legacy } },
  );
  expect(screen.getByText("Result based on the recorded report")).toBeTruthy();
  expect(
    screen.getByText(
      "This task remains blocked. Required evidence or prerequisites are still missing.",
    ),
  ).toBeTruthy();
  expect(screen.queryByText(/process-123/)).toBeNull();
  expect(
    screen.queryByRole("button", { name: "Reason and evidence" }),
  ).toBeNull();
  expect(screen.queryByText("Missing browser receipt process-123.")).toBeNull();
});

it("does not show the previous final answer when an invocation has resumed", () => {
  setup({ status: "running" }, { status: "running" });
  expect(screen.queryByText(answer)).toBeNull();
  expect(screen.getByText("Running")).toBeTruthy();
});

it("preserves a user's quoted report as user input during execution", () => {
  const quote = JSON.stringify({
    summary: "Please explain this report.",
    user_answer: "Quoted material",
  });
  setup({ status: "running" }, { status: "running" }, [
    {
      id: "question",
      invocation_id: "child",
      role: "user",
      status: "completed",
      content_blocks: [{ type: "text", text: quote }],
    },
  ]);
  expect(screen.getByText(quote)).toBeTruthy();
});

it("does not label a completed negative review as an execution crash", () => {
  const failed = {
    ...report,
    status: "failed",
    findings: ["Button does not respond."],
  };
  const { container } = setup(
    { structured_result: failed },
    { result: { structured_result: failed } },
  );
  expect(screen.getByText("Execution finished")).toBeTruthy();
  expect(screen.getByText("Check failed")).toBeTruthy();
  expect(container.querySelector(".agent-error")).toBeNull();
});

it("keeps actual execution failures visible without presenting an old success answer", () => {
  setup(
    { status: "failed", summary: "Provider request timed out." },
    { status: "failed" },
  );
  expect(screen.getByText("Failed")).toBeTruthy();
  expect(screen.getByText("Provider request timed out.")).toBeTruthy();
  expect(screen.queryByText(answer)).toBeNull();
});
