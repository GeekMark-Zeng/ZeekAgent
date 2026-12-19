import { expect, it } from "vitest";
import {
  conversationEntries,
  type ActivityGroup,
} from "../../packages/client-core/conversation/conversation-activity";
import type { RecordValue } from "../../packages/client-core/records";

function call(
  id: string,
  seconds: number,
  patch: RecordValue = {},
): RecordValue {
  return {
    id,
    session_id: "session",
    turn_id: "turn",
    invocation_id: "agent",
    role: "assistant",
    status: "completed",
    created_at: new Date(Date.UTC(2026, 9, 12, 12, 0, seconds)).toISOString(),
    content_blocks: [
      {
        type: "tool_call",
        tool_call_id: id,
        tool_name: "read_file",
        data: { path: id },
      },
    ],
    ...patch,
  };
}

function activities(messages: RecordValue[]) {
  return conversationEntries(messages).filter(
    (entry): entry is ActivityGroup => entry.kind === "activity",
  );
}

it("retains retry notices in the same activity group across history reload", () => {
  const retry = call("retry", 1, {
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
  });
  const messages = [
    call("a", 0),
    retry,
    call("b", 2),
    call("answer", 3, {
      content_blocks: [{ type: "text", text: "Checks passed." }],
    }),
  ];
  const groups = activities(JSON.parse(JSON.stringify(messages)));
  expect(groups).toHaveLength(1);
  expect(groups[0].items.map((item) => item.kind)).toEqual([
    "tool",
    "retry",
    "tool",
  ]);
  expect(groups[0].closed).toBe(true);
  expect(groups[0].items[1]).toMatchObject({ message: { id: "retry" } });
});

it("groups uninterrupted activity until a reply regardless of elapsed time", () => {
  const groups = activities([call("a", 0), call("b", 29), call("c", 31)]);
  expect(groups.map((group) => group.operations.length)).toEqual([3]);
});

it.each(["session_id", "turn_id", "invocation_id"])(
  "separates operations when %s changes",
  (field) => {
    expect(
      activities([call("a", 0), call("b", 1, { [field]: "other" })]),
    ).toHaveLength(2);
  },
);

it("does not merge across an assistant conclusion or a user message", () => {
  const entries = conversationEntries([
    call("a", 0),
    {
      ...call("answer", 1),
      content_blocks: [{ type: "text", text: "Verified successfully." }],
    },
    call("b", 2),
    {
      ...call("user", 3),
      role: "user",
      content_blocks: [{ type: "text", text: "Continue." }],
    },
    call("c", 4),
  ]);
  expect(entries.map((entry) => entry.kind)).toEqual([
    "activity",
    "message",
    "activity",
    "message",
    "activity",
  ]);
});

it("places a runtime marker between adjacent tool groups", () => {
  const entries = conversationEntries(
    [call("a", 0), call("b", 1)],
    new Set(["a"]),
  );
  expect(entries.map((entry) => entry.kind)).toEqual([
    "activity",
    "boundary",
    "activity",
  ]);
  expect(entries[1]).toMatchObject({ messageId: "a" });
});

it.each(["delegation_summary"])(
  "keeps explicit %s visible even when accompanied by a tool",
  (kind) => {
    const tool = call("a", 0);
    const entries = conversationEntries([
      {
        ...tool,
        content_blocks: [
          { type: "text", text: "Important conclusion.", data: { kind } },
          ...(tool.content_blocks as RecordValue[]),
        ],
      },
      call("b", 1),
    ]);
    expect(entries.map((entry) => entry.kind)).toEqual([
      "message",
      "activity",
      "activity",
    ]);
    expect(entries[0]).toMatchObject({
      message: {
        content_blocks: [
          { text: "Important conclusion." },
          ...(tool.content_blocks as RecordValue[]),
        ],
      },
    });
  },
);

it("keeps artifacts visible and does not combine activity across their boundary", () => {
  const entries = conversationEntries([
    call("a", 0),
    {
      ...call("artifact", 1),
      content_blocks: [{ type: "artifact", artifact_id: "file-output" }],
    },
    call("b", 2),
  ]);
  expect(entries.map((entry) => entry.kind)).toEqual([
    "activity",
    "message",
    "activity",
  ]);
  expect(entries[1]).toMatchObject({
    message: { content_blocks: [{ artifact_id: "file-output" }] },
  });
});

it("pairs a late result with its original call without adding a duplicate operation", () => {
  const result = call("result", 60, {
    role: "tool",
    content_blocks: [
      {
        type: "tool_result",
        tool_call_id: "a",
        tool_name: "read_file",
        text: "Original result",
        data: { status: "succeeded" },
      },
    ],
  });
  const groups = activities([call("a", 0), call("b", 35), result, result]);
  expect(groups.map((group) => group.operations.length)).toEqual([2]);
  expect(groups[0].operations[0]).toMatchObject({
    call: { message: { id: "a" } },
    result: { block: { text: "Original result" } },
  });
});

it("preserves orphan results without inventing a matching request", () => {
  const groups = activities([
    call("result", 0, {
      role: "tool",
      content_blocks: [
        {
          type: "tool_result",
          tool_call_id: "unloaded-call",
          tool_name: "read_file",
          text: "Available output",
        },
      ],
    }),
  ]);
  expect(groups[0].operations[0].call).toBeUndefined();
  expect(groups[0].operations[0].result?.block.text).toBe("Available output");
});

it("does not infer missing ownership but does not require timestamps to group a known owner", () => {
  const groups = activities([
    call("a", 0, { invocation_id: null }),
    call("b", 1, { invocation_id: null }),
    call("c", 2, { created_at: null }),
    call("d", 3),
  ]);
  expect(groups).toHaveLength(3);
});

it("keeps reasoning in order inside the same activity interval", () => {
  const entries = conversationEntries([
    call("a", 0),
    {
      ...call("thought", 1),
      content_blocks: [
        { type: "reasoning", text: "Recorded model reasoning." },
      ],
    },
    call("b", 2),
  ]);
  expect(entries.map((entry) => entry.kind)).toEqual(["activity"]);
  expect((entries[0] as ActivityGroup).items.map((item) => item.kind)).toEqual([
    "tool",
    "reasoning",
    "tool",
  ]);
});

it("pairs a reused identifier with the latest unmatched canonical call", () => {
  const request = {
    type: "tool_call",
    tool_call_id: "reused",
    tool_name: "read_file",
  };
  const groups = activities([
    call("first", 0, {
      content_blocks: [{ ...request, block_id: "first-block" }],
    }),
    call("second", 1, {
      content_blocks: [{ ...request, block_id: "second-block" }],
    }),
    call("result", 2, {
      role: "tool",
      content_blocks: [
        {
          ...request,
          type: "tool_result",
          block_id: "result-block",
          text: "Latest result",
        },
      ],
    }),
  ]);
  expect(groups[0].operations).toHaveLength(2);
  expect(groups[0].operations[0].result).toBeUndefined();
  expect(groups[0].operations[1].result?.block.text).toBe("Latest result");
});

it("deduplicates only the same canonical result without consuming a later pending call", () => {
  const request = {
    type: "tool_call",
    tool_call_id: "reused",
    tool_name: "read_file",
  };
  const result = call("result", 1, {
    role: "tool",
    content_blocks: [
      {
        ...request,
        type: "tool_result",
        block_id: "result-block",
        text: "First result",
      },
    ],
  });
  const first = call("first", 0, {
    content_blocks: [{ ...request, block_id: "first-block" }],
  });
  const groups = activities([
    first,
    first,
    result,
    call("second", 2, {
      content_blocks: [{ ...request, block_id: "second-block" }],
    }),
    result,
  ]);
  expect(groups[0].operations).toHaveLength(2);
  expect(groups[0].operations[0].result?.message.id).toBe("result");
  expect(groups[0].operations[1].result).toBeUndefined();
});
