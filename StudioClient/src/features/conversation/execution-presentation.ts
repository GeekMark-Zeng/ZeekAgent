import { record, records, text, type RecordValue } from "../../state/records";
import { conversationBlocks } from "./conversation-activity";

function visibleMessage(message: RecordValue) {
  return conversationBlocks(message).some(
    (block) =>
      block.type !== "reasoning" &&
      (block.type !== "text" || text(block.text).trim()),
  );
}

function progressBlocks(message: RecordValue) {
  return conversationBlocks(message).filter(
    (block) =>
      block.type === "text" &&
      text(block.text).trim() &&
      !record(block.data).kind,
  );
}

function confirmedDeliveries(run: RecordValue, messages: RecordValue[]) {
  return records(run.phases)
    .filter(
      (phase) =>
        phase.phase === "response" &&
        phase.status === "completed" &&
        (phase.generation !== run.generation ||
          (run.status === "succeeded" && !run.awaiting_children)),
    )
    .map<RecordValue>((phase) => ({
      generation: phase.generation,
      ...record(record(phase.details).delivery),
    }))
    .filter((delivery) =>
      messages.some(
        (message) =>
          message.id === delivery.final_message_id &&
          message.role === "assistant" &&
          message.status === "completed" &&
          conversationBlocks(message).some((block) =>
            block.type === "text"
              ? text(block.text).trim()
              : ["image", "artifact"].includes(text(block.type)),
          ),
      ),
    );
}

export function deliveredOutcome(run: RecordValue, messages: RecordValue[]) {
  if (run.status !== "succeeded" || run.awaiting_children) return undefined;
  const phase = [...records(run.phases)]
    .reverse()
    .find(
      (item) =>
        item.phase === "response" &&
        item.status === "completed" &&
        item.generation === run.generation,
    );
  const delivery = record(record(phase?.details).delivery);
  const final = messages.find(
    (message) => message.id === delivery.final_message_id,
  );
  if (
    !final ||
    final.role !== "assistant" ||
    final.status !== "completed" ||
    !conversationBlocks(final).some((block) =>
      block.type === "text"
        ? text(block.text).trim()
        : ["image", "artifact"].includes(text(block.type)),
    )
  )
    return undefined;
  return delivery;
}

export type TimelineSection =
  | { kind: "messages"; key: string; messages: RecordValue[] }
  | {
      kind: "process";
      key: string;
      messages: RecordValue[];
      run: RecordValue;
      last: boolean;
    }
  | { kind: "continuation"; key: string; message?: RecordValue }
  | { kind: "outcome"; key: string; run: RecordValue; delivery?: RecordValue };

/** Preserve task boundaries and use invocation ownership before any turn fallback. */
export function executionSections(
  messages: RecordValue[],
  runs: RecordValue[],
  invocations: Record<string, RecordValue>,
): TimelineSection[] {
  const visible = messages.filter(visibleMessage);
  const byId = new Map(runs.map((run) => [text(run.id), run]));
  const byTurn = new Map<string, RecordValue[]>();
  for (const run of runs) {
    const turn = text(run.turn_id);
    byTurn.set(turn, [...(byTurn.get(turn) || []), run]);
  }
  const owner = (message: RecordValue) => {
    const invocation = text(message.invocation_id);
    if (invocation) return byId.get(text(invocations[invocation]?.run_id));
    const candidates = byTurn.get(text(message.turn_id)) || [];
    return candidates.length === 1 ? candidates[0] : undefined;
  };
  const last = new Map<string, string>();
  const owned = new Map<string, RecordValue[]>();
  for (const message of visible) {
    const run = owner(message);
    if (run) {
      const id = text(run.id);
      last.set(id, text(message.id));
      const rows = owned.get(id);
      if (rows) rows.push(message);
      else owned.set(id, [message]);
    }
  }
  const deliveries = new Map(
    runs.map((run) => [
      text(run.id),
      deliveredOutcome(run, owned.get(text(run.id)) || []),
    ]),
  );
  const confirmed = new Map(
    runs.map((run) => [
      text(run.id),
      confirmedDeliveries(run, owned.get(text(run.id)) || []),
    ]),
  );
  const positions = new Map(
    visible.map((message, index) => [message.id, index]),
  );
  const sections: TimelineSection[] = [];
  const latestProcess = new Map<
    string,
    Extract<TimelineSection, { kind: "process" }>
  >();
  let process: Extract<TimelineSection, { kind: "process" }> | undefined;
  for (const [index, message] of visible.entries()) {
    const run = owner(message);
    const id = text(run?.id);
    const delivery = deliveries.get(id);
    const answer = confirmed
      .get(id)
      ?.find((item) => item.final_message_id === message.id);
    const finished =
      !!run &&
      !run.awaiting_children &&
      (!!delivery ||
        ["failed", "cancelled", "paused", "recovery_required"].includes(
          text(run.status),
        ));
    // A saved question answer continues this execution; it is not a new task.
    // Keep it visible until its own run has a confirmed, later final answer.
    const answeredWithinTask =
      !!delivery &&
      (positions.get(delivery.final_message_id) ?? -1) > index &&
      records(message.content_blocks).some(
        (block) => record(block.data).kind === "question_answer",
      );
    if (
      delivery &&
      (positions.get(delivery.final_message_id) ?? -1) > index &&
      message.role === "user" &&
      !answeredWithinTask &&
      process?.run.id === id
    ) {
      // Steering continues one execution, but should not leave an apparently
      // unanswered conversation round after folding. Reuse public progress only.
      process.last = false;
      const latest = [...process.messages].reverse().find((candidate) => {
        const invocation = invocations[text(candidate.invocation_id)];
        return (
          candidate.role === "assistant" &&
          candidate.status === "completed" &&
          invocation?.kind === "main_agent" &&
          !invocation.parent_id &&
          progressBlocks(candidate).length > 0
        );
      });
      const blocks = latest ? progressBlocks(latest) : [];
      if (latest) {
        process.messages = process.messages
          .map((candidate) =>
            candidate === latest
              ? {
                  ...candidate,
                  content_blocks: records(candidate.content_blocks).filter(
                    (block) => !blocks.includes(block),
                  ),
                }
              : candidate,
          )
          .filter(visibleMessage);
        if (!process.messages.length) sections.pop();
      }
      sections.push({
        kind: "continuation",
        key: `continuation:${id}:${message.id}`,
        message: latest ? { ...latest, content_blocks: blocks } : undefined,
      });
      process = undefined;
    }
    const foldable =
      finished && (message.role !== "user" || answeredWithinTask) && !answer;
    if (foldable && run) {
      if (!process || process.run.id !== id) {
        process = {
          kind: "process",
          key: `process:${id}:${run.generation}:${message.id}`,
          messages: [],
          run,
          last: true,
        };
        const previous = latestProcess.get(id);
        if (previous) previous.last = false;
        latestProcess.set(id, process);
        sections.push(process);
      }
      process.messages.push(message);
    } else {
      process = undefined;
      const previous = sections.at(-1);
      if (previous?.kind === "messages") previous.messages.push(message);
      else
        sections.push({
          kind: "messages",
          key: text(message.id),
          messages: [message],
        });
    }
    if (answer && run) {
      sections.push({
        kind: "outcome",
        key: `outcome:${id}:${message.id}`,
        run,
        delivery: answer,
      });
      process = undefined;
    } else if (
      !delivery &&
      run &&
      message.id === last.get(id) &&
      [
        "succeeded",
        "failed",
        "cancelled",
        "paused",
        "recovery_required",
      ].includes(text(run.status))
    ) {
      sections.push({ kind: "outcome", key: `outcome:${id}`, run, delivery });
      process = undefined;
    }
  }
  return sections;
}
