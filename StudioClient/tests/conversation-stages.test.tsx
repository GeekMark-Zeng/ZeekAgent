// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { CompactConversationMessages } from "../src/features/conversation/CompactConversationMessages";
import { MessageView } from "../src/features/conversation/MessageView";
import { PreferencesProvider } from "../src/preferences";
import type { RecordValue } from "../src/state/records";
import { ClientTestContext, clientContext } from "./client-test-context";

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
const handoff = {
  id: "handoff",
  role: "assistant",
  status: "completed",
  turn_id: "turn",
  created_at: "2026-10-19T10:00:59Z",
  content_blocks: [
    {
      type: "text",
      text: "Everything is complete. RAW_IMPLEMENTATION_HANDOFF",
    },
  ],
};
function setup(messages: RecordValue[], current: RecordValue = run) {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  return render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <CompactConversationMessages
          messages={messages}
          activeTools={[]}
          run={current}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
}

it("presents a pre-verification handoff as pending progress instead of a final delivery", () => {
  setup([handoff]);
  expect(
    screen.getByText("Implementation submitted; verification follows."),
  ).toBeTruthy();
  expect(screen.queryByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Show stage record" }));
  expect(screen.getByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeTruthy();
  expect(handoff.content_blocks[0].text).toContain("Everything is complete.");
});

it("keeps a successful final response visible and earlier handoffs scoped to their stage", () => {
  setup(
    [
      handoff,
      {
        ...handoff,
        id: "final",
        created_at: "2026-10-19T10:03:00Z",
        content_blocks: [{ type: "text", text: "FINAL_VERIFIED_DELIVERY" }],
      },
    ],
    {
      ...run,
      status: "succeeded",
      phases: [
        ...run.phases,
        {
          phase: "response",
          details: {
            timing: {
              started_at: "2026-10-19T10:02:00Z",
              finished_at: "2026-10-19T10:03:10Z",
            },
          },
        },
      ],
    },
  );
  expect(screen.getByText("FINAL_VERIFIED_DELIVERY")).toBeTruthy();
  expect(screen.queryByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeNull();
});

it("does not hide a conversation answer when verification was skipped", () => {
  setup([handoff], {
    ...run,
    status: "succeeded",
    phases: [run.phases[0], { phase: "verify", status: "skipped" }],
  });
  expect(screen.getByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeTruthy();
});

it("keeps streaming progress visible without presenting it as final delivery", () => {
  setup([{ ...handoff, status: "streaming" }]);
  expect(
    screen.getByText(
      "Work is in progress; independent verification is still pending.",
    ),
  ).toBeTruthy();
  expect(screen.getByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeTruthy();
});

it("does not promise automatic verification for a paused run", () => {
  setup([handoff], { ...run, status: "paused" });
  expect(screen.getByText("Implementation stage record.")).toBeTruthy();
  expect(
    screen.queryByText("Implementation submitted; verification follows."),
  ).toBeNull();
});

it("keeps an answer from another turn visible", () => {
  setup([{ ...handoff, turn_id: "earlier-turn" }]);
  expect(screen.getByText(/RAW_IMPLEMENTATION_HANDOFF/)).toBeTruthy();
});

it("presents repair handoffs as awaiting re-verification", () => {
  setup([{ ...handoff, created_at: "2026-10-19T10:02:00Z" }], {
    ...run,
    phases: [
      ...run.phases,
      {
        phase: "fix",
        details: { timing: { started_at: "2026-10-19T10:01:10Z" } },
      },
    ],
  });
  expect(
    screen.getByText("Repairs submitted; re-verification follows."),
  ).toBeTruthy();
});

it("keeps failed check status visible and the original report available without changing it", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "en" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <MessageView
          message={{
            id: "blocked",
            role: "assistant",
            content_blocks: [
              {
                type: "text",
                text: "RAW_BLOCKED_EVIDENCE",
                data: {
                  kind: "verification_summary",
                  status: "incomplete",
                  checks: [{ name: "acceptance", status: "blocked" }],
                },
              },
            ],
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByText("Verification remains unresolved; progress is saved."),
  ).toBeTruthy();
  expect(screen.getByText("blocked")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show stage record" }));
  expect(screen.getByText("RAW_BLOCKED_EVIDENCE")).toBeTruthy();
});

it("localizes service verification progress without copying the English report into the conversation", () => {
  localStorage.setItem(
    "zeek-studio-appearance",
    JSON.stringify({ language: "zh" }),
  );
  render(
    <PreferencesProvider>
      <ClientTestContext value={clientContext()}>
        <MessageView
          message={{
            id: "summary",
            role: "assistant",
            content_blocks: [
              {
                type: "text",
                text: "Verification completed: RAW_ENGLISH_REPORT",
                data: {
                  kind: "verification_summary",
                  status: "completed",
                  checks: [{ name: "acceptance", status: "passed" }],
                },
              },
            ],
          }}
        />
      </ClientTestContext>
    </PreferencesProvider>,
  );
  expect(
    screen.getByText(
      "\u9a8c\u6536\u5df2\u901a\u8fc7\uff0c\u6b63\u5728\u6574\u7406\u6700\u7ec8\u7b54\u590d\u3002",
    ),
  ).toBeTruthy();
  expect(screen.getByText("\u901a\u8fc7")).toBeTruthy();
  expect(screen.queryByText(/RAW_ENGLISH_REPORT/)).toBeNull();
});
