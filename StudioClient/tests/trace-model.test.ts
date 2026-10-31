import { describe, expect, it } from "vitest";
import type { ServiceEvent } from "../src/bridge/protocol";
import type { RecordValue } from "../src/state/records";
import traceTranslations from "../src/locales/trace.zh.json";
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
  it.each([
    [{ fragment_count: 1 }, "Thinking time not recorded"],
    [{ fragment_count: Number.NaN }, "Thinking time not recorded"],
    [{ format: "unrecognized" }, "Thinking time not recorded"],
    [{ last_observed_at: "invalid" }, "Thinking time not recorded"],
    [
      { last_observed_at: "2026-10-30T00:00:00Z" },
      "Thinking time not recorded",
    ],
    [
      { last_observed_at: "2026-10-31T00:00:00.500Z" },
      "Thought for less than a second",
    ],
    [{ last_observed_at: "2026-10-31T00:00:12Z" }, "Thought for 12s"],
    [{ last_observed_at: "2026-10-31T01:02:03Z" }, "Thought for 1h 2m 3s"],
  ])(
    "formats observed thinking without inventing unavailable intervals: %j",
    (overrides, expected) => {
      const rows = buildTrace({
        messages: [
          message("timing", [
            {
              type: "reasoning",
              data: {
                reasoning_timing: {
                  format: "zeek.reasoning-timing/1",
                  first_observed_at: "2026-10-31T00:00:00Z",
                  last_observed_at: "2026-10-31T00:01:12Z",
                  fragment_count: 2,
                  ...overrides,
                },
              },
            },
          ]),
        ],
        invocations,
        run: {},
        events: [],
      });
      expect(rows[0].preview).toBe(expected);
    },
  );
  it("localizes ongoing thinking time using recorded output without adding a live timer", () => {
    const dictionary: Record<string, string> = traceTranslations;
    const rows = buildTrace(
      {
        messages: [
          message(
            "timing",
            [
              {
                type: "reasoning",
                data: {
                  reasoning_timing: {
                    format: "zeek.reasoning-timing/1",
                    first_observed_at: "2026-10-31T00:00:00Z",
                    last_observed_at: "2026-10-31T00:01:12Z",
                    fragment_count: 2,
                  },
                },
              },
            ],
            { status: "streaming" },
          ),
        ],
        invocations,
        run: { status: "running" },
        events: [],
      },
      (value) => dictionary[value] || value,
    );
    expect(rows[0].preview).toBe("\u5df2\u601d\u8003 1\u520612\u79d2");
  });
  it("settles earlier reasoning blocks and does not duplicate streamed deltas", () => {
    const thought = {
      type: "reasoning",
      block_id: "thought",
      text: "Recorded analysis",
    };
    const snapshot = message("stream", [thought], {
      status: "streaming",
      version: 1,
    });
    const input = {
      messages: [snapshot],
      invocations,
      run: { id: "run", status: "running" },
      events: [event(1, "reasoning.delta", { text: "Already in the message" })],
    };
    expect(buildTrace(input)).toMatchObject([
      { category: "reasoning", status: "Thinking...", messageId: "stream" },
    ]);
    const newer = {
      ...snapshot,
      version: 2,
      content_blocks: [
        thought,
        { type: "text", text: "The answer is streaming." },
      ],
    };
    expect(buildTrace({ ...input, messages: [snapshot, newer] })).toMatchObject(
      [
        { category: "reasoning", status: "Completed" },
        { category: "response", status: "Streaming" },
      ],
    );
    expect(buildTrace({ ...input, streamState: "disconnected" })).toMatchObject(
      [{ category: "reasoning", status: "Run updates unavailable" }],
    );
  });

  it("keeps reasoning scoped to the selected Agent", () => {
    const input = {
      messages: [
        message("main-thought", [
          { type: "reasoning", text: "Main observations" },
        ]),
        message(
          "child-thought",
          [{ type: "reasoning", text: "Child observations" }],
          {
            invocation_id: "child",
          },
        ),
      ],
      invocations,
      run: {},
      events: [],
    };
    expect(buildTrace(input).map((row) => row.messageId)).toEqual([
      "main-thought",
    ]);
    expect(
      buildTrace({ ...input, selectedInvocationId: "child" }).map(
        (row) => row.messageId,
      ),
    ).toEqual(["child-thought"]);
  });

  it.each(["run_shell", "run_validation", "run_browser"])(
    "shows a nonzero %s exit as failed even when tool delivery succeeded",
    (toolName) => {
      const output = {
        ...result,
        tool_name: toolName,
        data: { status: "success" },
        text: JSON.stringify({ status: "exited", exit_code: 1 }),
      };
      const rows = buildTrace({
        messages: [
          message("request", [{ ...call, tool_name: toolName }]),
          message("result", [output], { role: "tool" }),
        ],
        invocations,
        run: {},
        events: [
          event(1, "tool.execution", {
            tool_call_id: "call",
            status: "succeeded",
          }),
        ],
      });
      expect(rows[0].status).toBe("Failed");
      expect(output.data.status).toBe("success");
    },
  );

  it.each([0, null])(
    "does not invent a command failure for exit %s",
    (exitCode) => {
      const rows = buildTrace({
        messages: [
          message("result", [
            {
              ...result,
              tool_name: "run_validation",
              data: { status: "success" },
              text: JSON.stringify({ status: "exited", exit_code: exitCode }),
            },
          ]),
        ],
        invocations,
        run: {},
        events: [],
      });
      expect(rows[0].status).toBe(
        exitCode === null ? "Result received" : "Succeeded",
      );
    },
  );

  it("does not treat exit-looking source text as a command result", () => {
    const rows = buildTrace({
      messages: [
        message("result", [
          {
            ...result,
            tool_name: "read_file",
            data: { status: "success" },
            text: JSON.stringify({ status: "exited", exit_code: 1 }),
          },
        ]),
      ],
      invocations,
      run: {},
      events: [],
    });
    expect(rows[0].status).toBe("Succeeded");
  });

  it("explains tool-free summary inputs and identifies a truncated output", () => {
    const rows = buildTrace({
      messages: [],
      invocations,
      run: {},
      events: [],
      contexts: [
        {
          id: "summary",
          invocation_id: "main",
          version: 1,
          message_ids: ["one", "two", "three"],
          estimated_input_tokens: 4472,
          diagnostics: [
            { code: "summary_input_projection" },
            {
              code: "model_output_contract",
              details: { schema_name: "ConversationSummary" },
            },
            {
              code: "context_token_estimate",
              details: { tool_names: [], tools_parameter_present: true },
            },
            {
              code: "model_output_completion",
              details: {
                status: "incomplete",
                incomplete_reason: "max_output_tokens",
              },
            },
          ],
        },
      ],
    });
    expect(rows[0].preview).toContain("History summary");
    expect(rows[0].preview).toContain("3 messages");
    expect(rows[0].preview).toContain("4,472");
    expect(rows[0].preview).toContain("0 tools");
    expect(rows[0].status).toBe("Output limit reached");
  });

  it("labels intent assembly and missing observations without inventing token counts", () => {
    const rows = buildTrace({
      messages: [],
      invocations,
      run: {},
      events: [],
      contexts: [
        {
          id: "intent",
          invocation_id: "main",
          diagnostics: [{ code: "intent_text_projection" }],
        },
        {
          id: "unknown",
          invocation_id: "main",
          diagnostics: [
            {
              code: "context_token_estimate",
              details: { tool_names: [], tools_parameter_present: false },
            },
          ],
        },
      ],
    });
    expect(rows[0].preview).toContain("Task intent");
    expect(rows[1].preview).toContain("Model input");
    expect(rows[1].preview).not.toContain("0 tools");
    expect(rows.every((row) => !row.preview.includes("0 tokens"))).toBe(true);
  });
  it.each(["run_shell", "run_validation", "run_browser"])(
    "shows direct program arguments in %s request previews",
    (toolName) => {
      const args = {
        program: "node",
        argv: ["-e", "console.log('$HOME && text')", ""],
      };
      const rows = buildTrace({
        messages: [
          message("direct", [
            {
              type: "tool_call",
              tool_name: toolName,
              tool_call_id: "direct",
              data: args,
            },
          ]),
        ],
        invocations,
        run: { id: "run" },
        events: [],
      });
      expect(JSON.parse(rows[0].preview)).toEqual(args);
    },
  );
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

  it("shows the observed thinking interval and an explicit fallback for older records", () => {
    const rows = buildTrace({
      messages: [
        message("timed", [
          {
            type: "reasoning",
            data: {
              reasoning_timing: {
                format: "zeek.reasoning-timing/1",
                first_observed_at: "2026-10-31T00:00:00Z",
                last_observed_at: "2026-10-31T00:01:12Z",
                fragment_count: 2,
              },
            },
          },
          { type: "reasoning", text: null },
        ]),
      ],
      invocations,
      run: { id: "run" },
      events: [],
    });
    expect(rows.map((row) => row.preview)).toEqual([
      "Thought for 1m 12s",
      "Thinking time not recorded",
    ]);
  });
  it("keeps reasoning before replies while pairing tool requests and results", () => {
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
      "response",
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
    expect(filterTrace(rows, "reasoning", "provider reasoning")).toEqual([
      rows[1],
    ]);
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

  it("excludes status events, heartbeats and deltas while attaching tool execution evidence", () => {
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
    expect(rows.map((row) => row.category)).toEqual(["tool"]);
    expect(rows[0].events).toHaveLength(1);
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
          { type: "text", text: `${"x".repeat(1000)} hidden evidence` },
        ]),
        message("empty-reasoning", [{ type: "reasoning" }]),
      ],
      invocations,
      run: {},
      events: [],
    });
    expect(rows.map((row) => row.messageId)).toEqual([
      "old",
      "empty-reasoning",
      "new",
    ]);
    expect(rows[0].preview.length).toBeLessThanOrEqual(240);
    expect(filterTrace(rows, "response", "hidden evidence")).toEqual([rows[0]]);
  });

  it("shows observed context inputs only for the selected Agent and keeps their actual skill and tool evidence", () => {
    const contexts = [
      {
        id: "ctx-main",
        version: 2,
        kind: "observed",
        invocation_id: "main",
        created_at: "2026-10-12T00:00:00Z",
        skill_names: ["quality"],
        diagnostics: [
          {
            code: "context_token_estimate",
            details: { tool_names: ["read_file"] },
          },
        ],
      },
      {
        id: "ctx-child",
        version: 3,
        kind: "observed",
        invocation_id: "child",
        skill_names: ["child-skill"],
      },
      { id: "future", kind: "projection", invocation_id: "main" },
    ];
    const input = { messages: [], invocations, run: {}, events: [], contexts };
    const main = buildTrace(input);
    expect(main).toHaveLength(1);
    expect(main[0]).toMatchObject({
      category: "context",
      context: contexts[0],
    });
    expect(filterTrace(main, "all", "read_file")).toHaveLength(1);
    expect(
      buildTrace({ ...input, selectedInvocationId: "child" }),
    ).toMatchObject([{ category: "context", context: contexts[1] }]);
  });
});
