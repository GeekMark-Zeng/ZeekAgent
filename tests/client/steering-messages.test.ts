import { expect, it } from "vitest";
import {
  withSteeringInputs,
  steeringReceipt,
} from "../../packages/client-core/conversation/steering-messages";

const run = { id: "run", turn_id: "turn" };
const input = {
  id: "input_guidance",
  run_id: "run",
  kind: "steer",
  status: "pending",
  version: 1,
  created_at: "2026-10-23T10:00:00Z",
  input: { content_blocks: [{ type: "text", text: "Keep keyboard support." }] },
};

it("shows durable accepted steering immediately even before a canonical message exists", () => {
  const original = {
    id: "original",
    role: "user",
    content_blocks: [{ type: "text", text: "Build the game." }],
  };
  const projected = withSteeringInputs([original], [input], run);
  expect(projected).toHaveLength(2);
  expect(projected[0]).toBe(original);
  expect(projected[1]).toMatchObject({
    role: "user",
    turn_id: "turn",
    source_ids: [input.id],
    content_blocks: input.input.content_blocks,
    run_input: { id: input.id, run_id: "run", status: "pending" },
  });
  expect(steeringReceipt(projected[1])?.status).toBe("pending");
});

it("replaces the provisional display with the canonical input once without moving it", () => {
  const canonical = {
    id: "message",
    role: "user",
    source_ids: [input.id],
    content_blocks: input.input.content_blocks,
  };
  const after = { id: "after", role: "assistant" };
  const projected = withSteeringInputs(
    [canonical, after],
    [{ ...input, status: "applied", version: 2 }],
    run,
  );
  expect(projected.map((item) => item.id)).toEqual(["message", "after"]);
  expect(steeringReceipt(projected[0])?.status).toBe("applied");
  expect(canonical).not.toHaveProperty("run_input");
});

it("does not expose another run's input or interpret ordinary text as a steering receipt", () => {
  expect(
    withSteeringInputs([], [{ ...input, run_id: "another" }], run),
  ).toEqual([]);
  expect(
    steeringReceipt({
      role: "user",
      content_blocks: [{ type: "text", text: "input_guidance" }],
    }),
  ).toBeUndefined();
});

it("uses canonical application evidence even when the input list still says pending", () => {
  const canonical = {
    id: "message",
    role: "user",
    source_ids: [input.id],
    content_blocks: input.input.content_blocks,
  };
  const [projected] = withSteeringInputs([canonical], [input], run);
  expect(steeringReceipt(projected)?.status).toBe("applied");
});

it("keeps superseded input visibly unapplied and does not acknowledge question answers as steering", () => {
  const [message] = withSteeringInputs(
    [],
    [{ ...input, status: "superseded", version: 2 }],
    run,
  );
  expect(steeringReceipt(message)?.status).toBe("superseded");
  expect(
    steeringReceipt({
      ...message,
      content_blocks: [
        { type: "text", text: "Yes", data: { kind: "question_answer" } },
      ],
    }),
  ).toBeUndefined();
});
