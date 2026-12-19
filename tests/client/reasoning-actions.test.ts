import { expect, it } from "vitest";
import { buildTrace } from "../../apps/studio/src/features/conversation/trace-model";
import type { RecordValue } from "../../packages/client-core/records";
import translations from "../../packages/design-system/locales/trace.zh.json";

const thought = { type: "reasoning", block_id: "thought", text: null };
const tool = (name: string) => ({
  type: "tool_call",
  tool_name: name,
  tool_call_id: name,
});
const input = (blocks: RecordValue[], status = "completed") => ({
  messages: [
    {
      id: "message",
      invocation_id: "main",
      role: "assistant",
      status,
      content_blocks: blocks,
    },
  ],
  invocations: [{ id: "main", status: "running" }],
  run: { id: "run", status: "running" },
  events: [],
});

it("describes actual following tools in the same response and limits the summary to three", () => {
  const rows = buildTrace(
    input([
      thought,
      tool("read_file"),
      tool("edit_file"),
      tool("run_shell"),
      tool("write_file"),
    ]),
  );
  expect(rows[0].preview).toBe(
    "Subsequent: Read file, Edit file, Run shell, ...",
  );
});

it("describes a following answer without interpreting its text", () => {
  expect(
    buildTrace(input([thought, { type: "text", text: "Result" }]))[0].preview,
  ).toBe("Followed by a response");
});

it("does not attribute a later response or another thinking block's tools to an earlier record", () => {
  const data = input([
    thought,
    { ...thought, block_id: "next" },
    tool("read_file"),
  ]);
  data.messages.push({
    id: "later",
    invocation_id: "main",
    role: "assistant",
    status: "completed",
    content_blocks: [{ type: "text", text: "Unrelated response" }],
  });
  const rows = buildTrace(data);
  expect(rows[0].preview).toBe("Expand to view the thinking record");
  expect(rows[1].preview).toBe("Subsequent: Read file");
});

it.each([
  ["streaming", "Thinking..."],
  ["failed", "Thinking interrupted"],
  ["superseded", "Thinking interrupted"],
  ["completed", "Expand to view the thinking record"],
])("shows a truthful fallback for %s thinking", (status, expected) => {
  expect(buildTrace(input([thought], status))[0].preview).toBe(expected);
});

it("localizes the action description without exposing private thinking or old timing metadata", () => {
  const dictionary: Record<string, string> = translations;
  const rows = buildTrace(
    input([
      {
        ...thought,
        text: "Long private reasoning",
        data: {
          reasoning_timing: {
            format: "zeek.reasoning-timing/1",
            fragment_count: 100,
          },
        },
      },
      tool("read_file"),
    ]),
    (value) =>
      dictionary[value] ||
      (value === "Read file" ? "\u8bfb\u53d6\u6587\u4ef6" : value),
  );
  expect(rows[0].preview).toBe("\u540e\u7eed\uff1a\u8bfb\u53d6\u6587\u4ef6");
});
