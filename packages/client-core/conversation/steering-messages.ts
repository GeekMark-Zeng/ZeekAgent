import { record, records, text, type RecordValue } from "../records";

export function isCoordinationExcerpt(message: RecordValue, block: RecordValue): boolean {
  const origin = record(block.data);
  return message.role === "user" && block.type === "text" &&
    origin.kind === "coordination_source_excerpt" && typeof origin.input_id === "string" &&
    Array.isArray(message.source_ids) && message.source_ids.includes(origin.input_id);
}

export function forwardedInputId(message: RecordValue): string {
  if (message.role !== "user") return "";
  const block = records(message.content_blocks).find(part => isCoordinationExcerpt(message, part));
  if (block) return text(record(block.data).input_id);
  // The native service attributes an unchanged user message only after
  // joining its version and digest to the dispatch receipt. Never classify
  // ordinary user input by its text or the prefix of an opaque source id.
  const ids = message.source_ids;
  return message.agent_name === "HyperAgent" && message.status === "completed" &&
    !message.invocation_id && !message.attempt_id && Array.isArray(ids) && ids.length === 1
    ? text(ids[0]) : "";
}

export function steeringReceipt(message: RecordValue): RecordValue | undefined {
  if (message.role !== "user") return undefined;
  if (
    records(message.content_blocks).some(
      (block) => record(block.data).kind === "question_answer",
    )
  )
    return undefined;
  const input = record(message.run_input);
  if (input.kind === "steer" && input.id) return input;
  // Canonical user messages with these source identities are written only when
  // RunInputService applies an accepted input. Original task messages have none.
  const source = Array.isArray(message.source_ids)
    ? message.source_ids.find(
        (id) => typeof id === "string" && id.startsWith("input_"),
      )
    : undefined;
  return source ? { id: source, kind: "steer", status: "applied" } : undefined;
}

/** Project saved inputs immediately; canonical messages replace their placeholders. */
export function withSteeringInputs(
  messages: RecordValue[],
  inputs: RecordValue[],
  run: RecordValue,
): RecordValue[] {
  const pending = new Map(
    inputs
      .filter(
        (input) =>
          input.kind === "steer" && input.id && input.run_id === run.id,
      )
      .map((input) => [text(input.id), input]),
  );
  const receipt = (input: RecordValue) => ({
    id: input.id,
    run_id: input.run_id,
    kind: input.kind,
    status: input.status,
  });
  const visible = messages.map((message) => {
    if (message.role !== "user") return message;
    const input = (Array.isArray(message.source_ids) ? message.source_ids : [])
      .map((id) => pending.get(String(id)))
      .find(Boolean);
    if (!input) return message;
    pending.delete(text(input.id));
    // A canonical source-linked user message is committed only at application.
    // A delayed list response must not turn it back into a pending placeholder.
    return { ...message, run_input: { ...receipt(input), status: "applied" } };
  });
  for (const input of pending.values()) {
    const blocks = records(record(input.input).content_blocks);
    if (!blocks.length) continue;
    visible.push({
      id: `input:${text(input.id)}`,
      turn_id: run.turn_id,
      role: "user",
      status: "completed",
      created_at: input.created_at,
      source_ids: [input.id],
      content_blocks: blocks,
      run_input: receipt(input),
    });
  }
  return visible;
}
