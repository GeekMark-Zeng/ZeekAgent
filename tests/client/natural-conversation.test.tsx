// @vitest-environment jsdom
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { ConversationTranscript } from "../../apps/studio/src/features/conversation/ConversationTranscript";
import { PreferencesProvider } from "../../apps/studio/src/preferences";
import type { RecordValue } from "../../packages/client-core/records";
import { ClientTestContext, clientContext } from "./client-test-context";
import { conversationEntries } from "../../packages/client-core/conversation/conversation-activity";
import { buildTrace } from "../../apps/studio/src/features/conversation/trace-model";

afterEach(() => {
  cleanup();
  localStorage.clear();
});
const run = {
  id: "run",
  turn_id: "turn",
  status: "running",
  phases: [
    {
      phase: "execute",
      details: {
        timing: {
          started_at: "2026-10-19T10:00:00Z",
          finished_at: "2026-10-19T10:01:00Z",
        },
      },
    },
    {
      phase: "verify",
      details: { timing: { started_at: "2026-10-19T10:01:01Z" } },
    },
  ],
};
const progress = {
  id: "progress",
  role: "assistant",
  status: "completed",
  turn_id: "turn",
  invocation_id: "main",
  created_at: "2026-10-19T10:00:59Z",
  content_blocks: [
    {
      type: "text",
      text: "The counter is implemented and the local checks pass. I am checking the actual controls next.",
    },
  ],
};
const summary = {
  id: "summary",
  role: "assistant",
  status: "completed",
  turn_id: "turn",
  invocation_id: "main",
  content_blocks: [
    {
      type: "text",
      text: "Verification completed: RAW_SERVICE_REPORT",
      data: { kind: "verification_summary", status: "completed" },
    },
  ],
};
const invocations = [
  { id: "main", kind: "main_agent", run_id: "run", status: "running" },
];
function setup(messages: RecordValue[]) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <ConversationTranscript
          messages={messages}
          invocations={invocations}
          run={run}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("shows conversational progress directly without folding or replacing it with a phase caption", () => {
  setup([progress]);
  expect(screen.getByText(progress.content_blocks[0].text)).toBeTruthy();
  expect(
    screen.queryByRole("button", { name: "Show stage record" }),
  ).toBeNull();
  expect(
    screen.queryByText("Implementation submitted; verification follows."),
  ).toBeNull();
});

it("keeps the conversation continuous without injecting an internal verification report", () => {
  setup([
    progress,
    summary,
    {
      ...progress,
      id: "final",
      content_blocks: [
        {
          type: "text",
          text: "The counter is ready. The checks passed, including reset behavior.",
        },
      ],
    },
  ]);
  expect(screen.getByText(progress.content_blocks[0].text)).toBeTruthy();
  expect(
    screen.getByText(
      "The counter is ready. The checks passed, including reset behavior.",
    ),
  ).toBeTruthy();
  expect(screen.queryByText(/RAW_SERVICE_REPORT/)).toBeNull();
  expect(
    screen.queryByText("Verification passed; preparing the final response."),
  ).toBeNull();
});

it("retains an internal report in the trace and preserves the run boundary", () => {
  const original = JSON.stringify(summary);
  const entries = conversationEntries([summary], new Set(["summary"]));
  expect(entries).toEqual([
    { kind: "boundary", key: "boundary:summary", messageId: "summary" },
  ]);
  const rows = buildTrace({
    messages: [summary],
    invocations,
    run,
    events: [],
  });
  expect(rows[0].preview).toContain("RAW_SERVICE_REPORT");
  expect(JSON.stringify(summary)).toBe(original);
});

it("does not hide user text or ordinary model text that mentions verification", () => {
  setup([
    { ...summary, id: "user", role: "user" },
    {
      ...progress,
      id: "quote",
      content_blocks: [
        {
          type: "text",
          text: "Verification completed: this is a quoted log, not a service message.",
        },
      ],
    },
  ]);
  expect(
    screen.getByText("Verification completed: RAW_SERVICE_REPORT"),
  ).toBeTruthy();
  expect(
    screen.getByText(
      "Verification completed: this is a quoted log, not a service message.",
    ),
  ).toBeTruthy();
});

it("keeps ordinary progress visible in a message containing an internal report block", () => {
  setup([{...progress,content_blocks:[...progress.content_blocks,...summary.content_blocks]}]);
  expect(screen.getByText(progress.content_blocks[0].text)).toBeTruthy();
  expect(screen.queryByText(/RAW_SERVICE_REPORT/)).toBeNull();
});
