import { describe, expect, it, vi } from "vitest";
import { RunProjection } from "../src/state/run-projection";
import type { ServiceEvent } from "../src/bridge/protocol";
const delta = (
  sequence: number,
  index: number,
  text: string,
  type = "message.delta",
): ServiceEvent => ({
  event_id: `e${sequence}`,
  sequence,
  type,
  timestamp: "2026-09-12T00:00:00Z",
  run_id: "r1",
  session_id: "s1",
  attempt_id: "a1",
  payload: {
    message_id: "m1",
    block_id: "b1",
    delta_index: index,
    text,
    arguments_delta: text,
  },
});
const ready = () => {
  const projection = new RunProjection();
  projection.restore({
    snapshot_version: 10,
    snapshot_cursor: "snapshot",
    run: { id: "r1", generation: 1 },
    messages: [],
    approvals: [],
    questions: [],
    inputs: [],
    invocations: [],
  });
  return projection;
};
it("preserves an accepted input body through application and ignores a late pending read", () => {
  const p = ready();
  const input = {
    id: "input_guidance",
    run_id: "r1",
    kind: "steer",
    version: 1,
    status: "pending",
    input: { content_blocks: [{ type: "text", text: "Keep the API stable" }] },
  };
  p.replaceCollection("inputs", [input]);
  p.apply(
    {
      ...delta(11, 0, ""),
      type: "input.applied",
      payload: {
        input_id: input.id,
        status: "applied",
        applied_generation: 1,
      },
    },
    "applied",
  );
  expect(p.snapshot().inputs[0]).toMatchObject({ ...input, status: "applied" });
  p.replaceCollection("inputs", [input]);
  expect(p.snapshot().inputs[0]).toMatchObject({ ...input, status: "applied" });
});
it("retires a suspended tool when its attempt finishes without a terminal tool event", () => {
  const p = ready();
  p.apply(
    {
      ...delta(11, 0, ""),
      type: "tool.execution",
      invocation_id: "child",
      generation: 1,
      payload: {
        tool_call_id: "blocked",
        tool_name: "report_agent_blocked",
        status: "running",
      },
    },
    "start",
  );
  p.apply(
    {
      ...delta(12, 0, ""),
      type: "attempt.finished",
      invocation_id: "child",
      generation: 1,
      payload: { attempt_id: "a1", kind: "tool", status: "cancelled" },
    },
    "suspended",
  );
  expect(p.snapshot().activeTools).toEqual([]);
});

it("clears only tools belonging to a child that stopped executing", () => {
  const p = ready();
  for (const [sequence, id] of [
    [11, "first"],
    [12, "second"],
  ] as const)
    p.apply(
      {
        ...delta(sequence, 0, ""),
        type: "tool.execution",
        invocation_id: id,
        generation: 1,
        payload: {
          tool_call_id: id,
          tool_name: "read_file",
          status: "running",
        },
      },
      id,
    );
  p.apply(
    {
      ...delta(13, 0, ""),
      type: "subagent.event",
      invocation_id: "first",
      generation: 1,
      payload: {
        kind: "invocation",
        invocation_id: "first",
        status: "waiting_input",
      },
    },
    "wait",
  );
  expect(p.snapshot().activeTools.map((event) => event.invocation_id)).toEqual([
    "second",
  ]);
  p.replaceRun({ id: "r1", version: 3, generation: 1, status: "paused" });
  expect(p.snapshot().activeTools).toEqual([]);
});

describe("Authoritative run projection", () => {
  it("keeps status transitions and cursor updates without retaining heartbeat duplicates", () => {
    const p = ready();
    for (const [sequence, status, generation] of [
      [11, "running", 1],
      [12, "running", 1],
      [13, "paused", 1],
      [14, "running", 1],
      [15, "running", 2],
      [16, "running", 2],
    ] as const) {
      p.apply(
        {
          ...delta(sequence, 0, ""),
          type: "run.status",
          generation,
          payload: { status, version: sequence },
        },
        `cursor-${sequence}`,
      );
    }
    expect(
      p
        .snapshot()
        .events.map((event) => [event.payload.status, event.generation]),
    ).toEqual([
      ["running", 1],
      ["paused", 1],
      ["running", 1],
      ["running", 2],
    ]);
    expect(p.snapshot().run).toMatchObject({
      status: "running",
      generation: 2,
      version: 16,
    });
    expect(p.snapshot().cursor).toBe("cursor-16");
  });
  it("does not let text fragments evict useful tool output from the event log", () => {
    const p = ready();
    p.apply(
      {
        ...delta(11, 0, ""),
        type: "tool.execution",
        payload: {
          tool_name: "read_file",
          tool_call_id: "call",
          status: "succeeded",
        },
      },
      "tool-result",
    );
    for (let i = 0; i < 1001; i++) p.apply(delta(12 + i, i, "x"), `delta-${i}`);
    expect(p.snapshot().events.map((event) => event.type)).toEqual([
      "tool.execution",
    ]);
    expect(p.snapshot().messages[0].content_blocks).toMatchObject([
      { text: "x".repeat(1001) },
    ]);
    p.dispose();
  });
  it("keeps active tools across the event buffer and clears them on completion", () => {
    const p = ready();
    const event = {
      ...delta(11, 0, ""),
      type: "tool.execution",
      generation: 1,
      invocation_id: "main",
      payload: {
        tool_call_id: "call",
        tool_name: "run_shell",
        status: "running",
      },
    };
    p.apply(event, "started");
    for (let i = 0; i < 1001; i++) p.apply(delta(12 + i, i, "x"), "later");
    expect(p.snapshot().activeTools).toHaveLength(1);
    p.apply(
      {
        ...event,
        sequence: 1013,
        payload: { ...event.payload, status: "succeeded" },
      },
      "done",
    );
    expect(p.snapshot().activeTools).toEqual([]);
    p.dispose();
  });
  it("keeps public replies while omitting hidden reasoning bodies from the display projection", () => {
    const p = ready();
    const message = {
      id: "m",
      content_blocks: [
        { type: "reasoning", text: "Recorded reasoning" },
        { type: "text", text: "Public reply" },
      ],
    };
    p.restore({ run: { id: "r1" }, snapshot_version: 10, messages: [message] });
    expect(p.snapshot().messages[0].content_blocks).toEqual([
      { type: "reasoning", text: null, data: null },
      { type: "text", text: "Public reply" },
    ]);
    p.replaceMessage({ ...message, version: 2, status: "completed" });
    expect(p.snapshot().messages[0]).toMatchObject({
      status: "completed",
      content_blocks: [
        { type: "reasoning", text: null },
        { type: "text", text: "Public reply" },
      ],
    });
  });
  it("keeps only observed thinking timing through deltas and snapshot recovery", () => {
    const p = ready();
    const timing = {
      format: "zeek.reasoning-timing/1",
      first_observed_at: "2026-10-31T00:00:00Z",
      last_observed_at: "2026-10-31T00:01:12Z",
      fragment_count: 2,
    };
    p.apply(delta(11, 0, "Private notes", "reasoning.delta"), "first");
    const next = delta(12, 1, "More notes", "reasoning.delta");
    next.payload.reasoning_timing = timing;
    p.apply(next, "next");
    const expected = {
      type: "reasoning",
      text: null,
      data: { reasoning_timing: timing },
    };
    expect(p.snapshot().messages[0]).toMatchObject({
      content_blocks: [expected],
    });
    const stale = delta(13, 1, "Repeated", "reasoning.delta");
    stale.payload.reasoning_timing = { ...timing, fragment_count: 99 };
    p.apply(stale, "duplicate");
    expect(p.snapshot().messages[0]).toMatchObject({
      content_blocks: [expected],
    });
    p.restore({
      run: { id: "r1" },
      snapshot_version: 20,
      messages: [
        {
          id: "m1",
          content_blocks: [
            {
              type: "reasoning",
              text: "Long saved reasoning",
              data: { reasoning_timing: timing, private_body: "Not retained" },
            },
          ],
        },
      ],
    });
    expect(p.snapshot().messages[0].content_blocks).toEqual([expected]);
    p.dispose();
  });
  it("tracks reasoning activity without accumulating its streamed body in browser memory", () => {
    vi.useFakeTimers();
    try {
      const p = ready();
      const listener = vi.fn();
      p.subscribe(listener);
      for (let i = 0; i < 200519; i++) {
        const fragment = delta(11 + i, i, "Working notes. ", "reasoning.delta");
        p.apply(fragment, `c${i}`);
        p.apply(fragment, `c${i}`);
      }
      expect(p.snapshot().messages[0]).toMatchObject({
        content_blocks: [{ type: "reasoning", text: null }],
      });
      expect(p.snapshot().events).toEqual([]);
      expect(JSON.stringify(p.snapshot()).length).toBeLessThan(2000);
      expect(listener).not.toHaveBeenCalled();
      vi.advanceTimersByTime(50);
      expect(listener).toHaveBeenCalledTimes(1);
      p.dispose();
    } finally {
      vi.useRealTimers();
    }
  });
  it("continues reasoning after reconnect without replaying the frozen snapshot prefix", () => {
    const p = ready();
    p.restore({
      run: { id: "r1" },
      snapshot_version: 20,
      messages: [
        {
          id: "m1",
          status: "streaming",
          attempt_id: "a1",
          content_blocks: [
            { block_id: "b1", type: "reasoning", text: "Saved notes. " },
          ],
        },
      ],
    });
    expect(
      p.apply(delta(20, 0, "Saved notes. ", "reasoning.delta"), "old"),
    ).toBe(false);
    p.apply(delta(21, 1, "Continued notes.", "reasoning.delta"), "new");
    p.apply(delta(22, 1, "Continued notes.", "reasoning.delta"), "duplicate");
    expect(p.snapshot().messages[0]).toMatchObject({
      content_blocks: [{ type: "reasoning", text: null }],
    });
    expect(p.snapshot().cursor).toBe("duplicate");
    p.dispose();
  });
  it("batches streamed text notifications but flushes a terminal event immediately", () => {
    vi.useFakeTimers();
    try {
      const p = ready();
      const listener = vi.fn();
      p.subscribe(listener);
      for (let i = 0; i < 100; i++) p.apply(delta(11 + i, i, "x"), `c${i}`);
      expect(listener).not.toHaveBeenCalled();
      vi.advanceTimersByTime(50);
      expect(listener).toHaveBeenCalledTimes(1);
      expect(p.snapshot().messages[0]).toMatchObject({
        content_blocks: [{ text: "x".repeat(100) }],
      });
      p.apply(delta(111, 100, "last"), "c111");
      p.apply(
        {
          ...delta(112, 101, ""),
          type: "run.finished",
          payload: { status: "succeeded", version: 3 },
        },
        "done",
      );
      expect(listener).toHaveBeenCalledTimes(2);
      expect(p.snapshot().run.status).toBe("succeeded");
      vi.advanceTimersByTime(50);
      expect(listener).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });
  it("does not resurrect a resolved approval from a slower collection read", () => {
    const p = ready();
    p.replaceCollection("approvals", [
      { id: "a1", version: 3, status: "approved" },
    ]);
    p.replaceCollection("approvals", [
      { id: "a1", version: 2, status: "pending" },
    ]);
    expect(p.snapshot().approvals[0].status).toBe("approved");
  });
  it("renders genuine partial deltas once without waiting for completion", () => {
    const p = ready();
    p.apply(delta(11, 0, "Hello "), "c11");
    p.apply(delta(12, 1, "world"), "c12");
    p.apply(delta(12, 1, "world"), "c12");
    p.apply(delta(13, 1, "world"), "c13");
    expect(p.snapshot().messages).toHaveLength(1);
    expect(p.snapshot().messages[0]).toMatchObject({
      status: "streaming",
      content_blocks: [{ text: "Hello world" }],
    });
  });
  it("replaces rewritten tool arguments rather than concatenating invalid JSON", () => {
    const p = ready();
    p.apply(delta(11, 0, '{"old":', "tool_call.delta"), "c11");
    const replacement = delta(12, 1, '{"new":true}', "tool_call.delta");
    replacement.payload.arguments_reset = true;
    p.apply(replacement, "c12");
    expect(p.snapshot().messages[0]).toMatchObject({
      content_blocks: [{ type: "tool_call", text: '{"new":true}', data: null }],
    });
  });
  it("never appends a different attempt to an existing answer", () => {
    const p = ready();
    p.apply(delta(11, 0, "First"), "c11");
    p.apply({ ...delta(12, 1, "Wrong"), attempt_id: "a2" }, "c12");
    expect(p.snapshot().messages[0]).toMatchObject({
      attempt_id: "a1",
      content_blocks: [{ text: "First" }],
    });
  });
  it("retains failed partial output and adopts the canonical completed message", () => {
    const p = ready();
    p.apply(delta(11, 0, "Partial"), "c11");
    p.apply({ ...delta(12, 1, ""), type: "message.failed" }, "c12");
    expect(p.snapshot().messages[0]).toMatchObject({
      status: "failed",
      content_blocks: [{ text: "Partial" }],
    });
    p.replaceMessage({
      id: "m2",
      version: 2,
      status: "completed",
      content_blocks: [{ type: "text", text: "Final" }],
    });
    expect(p.snapshot().messages.map((m) => m.status)).toEqual([
      "failed",
      "completed",
    ]);
  });
  it("restores pending decisions and discards events before the snapshot boundary", () => {
    const p = ready();
    p.restore({
      snapshot_version: 20,
      snapshot_cursor: "fresh",
      run: { id: "r1" },
      messages: [
        {
          id: "m1",
          status: "streaming",
          attempt_id: "a1",
          content_blocks: [{ block_id: "b1", text: "Saved " }],
        },
      ],
      approvals: [{ id: "approval", status: "pending" }],
      questions: [{ id: "question", status: "pending" }],
    });
    expect(p.apply(delta(19, 0, "duplicate"), "old")).toBe(false);
    p.apply(delta(21, 1, "continued"), "new");
    expect(p.snapshot().messages[0]).toMatchObject({
      content_blocks: [{ text: "Saved continued" }],
    });
    expect(p.snapshot().approvals[0].status).toBe("pending");
    expect(p.snapshot().questions[0].id).toBe("question");
  });
});
