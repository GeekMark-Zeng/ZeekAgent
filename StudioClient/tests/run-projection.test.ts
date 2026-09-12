import { describe, expect, it } from "vitest";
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
describe("Authoritative run projection", () => {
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
