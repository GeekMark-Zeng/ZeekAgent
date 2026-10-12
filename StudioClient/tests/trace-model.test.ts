import { describe, expect, it } from "vitest";
import type { ServiceEvent } from "../src/bridge/protocol";
import type { RecordValue } from "../src/state/records";
import {
  buildTrace,
  filterTrace,
} from "../src/features/conversation/trace-model";

const invocations = [
  { id: "main", kind: "main_agent", run_id: "run" },
  {
    id: "child",
    kind: "subagent",
    parent_id: "main",
    agent_ref: "builtin:tester",
    run_id: "run",
  },
];
function message(
  id: string,
  blocks: RecordValue[],
  overrides: RecordValue = {},
): RecordValue {
  return {
    id,
    invocation_id: "main",
    role: "assistant",
    status: "completed",
    created_at: "2026-10-12T00:00:00Z",
    content_blocks: blocks,
    ...overrides,
  };
}
function event(
  sequence: number,
  type: string,
  payload: RecordValue,
): ServiceEvent {
  return {
    event_id: `event-${sequence}`,
    sequence,
    type,
    timestamp: "2026-10-12T00:00:01Z",
    run_id: "run",
    invocation_id: "main",
    payload,
  };
}
const call = {
  type: "tool_call",
  tool_name: "write_file",
  tool_call_id: "call",
  data: { path: "index.html", content: "private file body" },
};
const result = {
  type: "tool_result",
  tool_name: "write_file",
  tool_call_id: "call",
  text: "Read the current file digest before changing it.",
  data: { status: "error" },
};

describe("recorded execution trace", () => {
  it("does not present an interrupted tool as still running after the run terminates", () => {
    const rows = buildTrace({
      messages: [message("call", [call])],
      invocations,
      run: { id: "run", status: "failed" },
      events: [
        event(1, "tool.execution", { tool_call_id: "call", status: "running" }),
      ],
    });
    expect(rows[0].status).toBe("No result recorded");
    expect(rows[0].events[0].payload.status).toBe("running");
  });

  it("pairs tool requests and results while preserving reasoning, outputs, and failures", () => {
    const rows = buildTrace({
      messages: [
        message("input", [{ type: "text", text: "Build a page" }], {
          role: "user",
          invocation_id: null,
        }),
        message("request", [
          { type: "reasoning", text: "Recorded provider reasoning" },
          { type: "text", text: "Updating the page" },
          call,
        ]),
        message("result", [result], { role: "tool" }),
        message("answer", [
          { type: "text", text: "The edit requires a fresh read" },
        ]),
      ],
      invocations,
      run: { id: "run" },
      events: [],
    });
    expect(rows.map((row) => row.category)).toEqual([
      "input",
      "reasoning",
      "output",
      "tool",
      "response",
    ]);
    expect(rows[3]).toMatchObject({
      title: "Write file",
      status: "Failed",
      request: call,
      result,
    });
    expect(filterTrace(rows, "all", "current file digest")).toEqual([rows[3]]);
    expect(filterTrace(rows, "all", "private file body")).toEqual([rows[3]]);
    expect(filterTrace(rows, "all", "write_file")).toEqual([rows[3]]);
    expect(
      filterTrace(rows, "all", "Localized tool", (value) =>
        value === "Write file" ? "Localized tool" : value,
      ),
    ).toEqual([rows[3]]);
  });

  it("does not leak child or unresolved invocation content into the main trace", () => {
    const messages = [
      message("main-message", [{ type: "text", text: "Main answer" }]),
      message("child-message", [{ type: "text", text: "Child answer" }], {
        invocation_id: "child",
      }),
      message(
        "unknown-message",
        [{ type: "text", text: "Unresolved answer" }],
        {
          invocation_id: "unknown",
        },
      ),
    ];
    const input = { messages, invocations, run: { id: "run" }, events: [] };
    expect(buildTrace(input).map((row) => row.preview)).toEqual([
      "Main answer",
    ]);
    expect(
      buildTrace({ ...input, selectedInvocationId: "child" }),
    ).toMatchObject([{ preview: "Child answer", agent: "tester" }]);
  });

  it("keeps status transitions without duplicate heartbeats, deltas, or paired tool events", () => {
    const rows = buildTrace({
      messages: [message("call", [call]), message("result", [result])],
      invocations,
      run: { id: "run" },
      events: [
        event(1, "tool.execution", { tool_call_id: "call", status: "running" }),
        event(2, "message.completed", { message_id: "result" }),
        event(3, "run.status", { status: "running", version: 2 }),
        event(4, "run.status", { status: "running", version: 3 }),
        event(5, "run.status", { status: "paused", version: 4 }),
        event(6, "reasoning.delta", { text: "Already in the message" }),
        {
          ...event(7, "run.finished", { status: "failed" }),
          run_id: "other-run",
        },
      ],
    });
    expect(rows.map((row) => row.category)).toEqual(["tool", "event", "event"]);
    expect(rows[0].events).toHaveLength(1);
    expect(rows.slice(1).map((row) => row.status)).toEqual([
      "Running",
      "Run paused",
    ]);
  });

  it("keeps separate executions when a provider reuses a tool call identifier", () => {
    const rows = buildTrace({
      messages: [
        message("call-1", [call]),
        message("result-1", [result]),
        message("call-2", [call]),
        message("result-2", [
          { ...result, text: "Saved", data: { status: "success" } },
        ]),
      ],
      invocations,
      run: { id: "run" },
      events: [],
    });
    expect(rows).toHaveLength(2);
    expect(rows.map((row) => row.status)).toEqual(["Failed", "Succeeded"]);
  });

  it("retains durable history order and searches beyond the bounded row preview", () => {
    const rows = buildTrace({
      messages: [
        message("new", [{ type: "text", text: "Latest" }], {
          created_at: "2026-10-12T00:02:00Z",
        }),
        message("old", [
          { type: "reasoning", text: `${"x".repeat(1000)} hidden evidence` },
        ]),
        message("empty-reasoning", [{ type: "reasoning" }]),
      ],
      invocations,
      run: {},
      events: [],
    });
    expect(rows.map((row) => row.messageId)).toEqual(["old", "new"]);
    expect(rows[0].preview.length).toBeLessThanOrEqual(240);
    expect(filterTrace(rows, "reasoning", "hidden evidence")).toEqual([
      rows[0],
    ]);
  });
});
