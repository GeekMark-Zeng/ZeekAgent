import { record, records, text, type RecordValue } from "../records";
import { conversationBlocks } from "./conversation-activity";
import { isCoordinationExcerpt, steeringReceipt } from "./steering-messages";
import { retryNotice } from "./retry-activity";

function visibleMessage(message: RecordValue) {
  return conversationBlocks(message).some(
    (block) =>
      block.type !== "text" ||
      text(block.text).trim() ||
      retryNotice(message, block),
  );
}

// The native runtime deliberately keeps the run unsuccessful when acceptance
// is blocked. Only its completed response phase can identify a saved answer.
export function incompleteResponse(run: RecordValue) {
  if (run.status !== "failed" || run.awaiting_children || typeof run.generation !== "number")
    return undefined;
  const response = records(run.phases).filter(
    phase => phase.generation === run.generation && phase.phase === "response",
  ).at(-1);
  const details = record(response?.details);
  const verdict = details.verification;
  if (response?.status !== "completed" || (verdict !== "blocked" && verdict !== "failed") ||
      !text(record(details.delivery).final_message_id))
    return undefined;
  return verdict;
}

function confirmedDeliveries(run: RecordValue, messages: RecordValue[]) {
  const incomplete = incompleteResponse(run);
  return records(run.phases)
    .filter(
      (phase) =>
        phase.phase === "response" &&
        phase.status === "completed" &&
        (phase.generation !== run.generation ||
          (run.status === "succeeded" && !run.awaiting_children) ||
          (incomplete && record(phase.details).verification === incomplete)),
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
  if ((run.status !== "succeeded" && !incompleteResponse(run)) || run.awaiting_children) return undefined;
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
      kind: "delivery";
      key: string;
      messages: [RecordValue];
      run: RecordValue;
      receipt: RecordValue;
    }
  | {
      kind: "process";
      key: string;
      messages: RecordValue[];
      run: RecordValue;
      last: boolean;
      verificationIncomplete?: boolean;
    }
  | { kind: "outcome"; key: string; run: RecordValue };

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
    const inputRun = text(record(message.run_input).run_id);
    if (inputRun) return byId.get(inputRun);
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
  const appendProcess = (message: RecordValue, run: RecordValue) => {
    const id = text(run.id);
    if (!process || process.run.id !== id) {
      process = {
        kind: "process",
        key: `process:${id}:${run.generation}:${message.id}`,
        messages: [],
        run,
        last: true,
        verificationIncomplete:
          !!incompleteResponse(run) || deliveries.get(id)?.verification_status === "incomplete",
      };
      const previous = latestProcess.get(id);
      if (previous) previous.last = false;
      latestProcess.set(id, process);
      sections.push(process);
    }
    process.messages.push(message);
  };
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
    // The workspace conversation keeps the user's addressed passages beside the
    // coordinator's instructions, including after the execution finishes.
    const steering = steeringReceipt(message);
    const inputBlocks = records(message.content_blocks);
    const addressed = !!steering && inputBlocks.some((block) => isCoordinationExcerpt(message, block));
    const inputWithinTask =
      !!delivery &&
      (positions.get(delivery.final_message_id) ?? -1) > index &&
      (inputBlocks.some(
        (block) => record(block.data).kind === "question_answer",
      ) ||
        (!!steering && !addressed && steering.status !== "pending"));
    const foldable =
      finished &&
      message.role !== "coordinator" &&
      (message.role !== "user" || inputWithinTask) &&
      !answer;
    if (foldable && run) {
      appendProcess(message, run);
    } else {
      const reasoning =
        answer && finished
          ? conversationBlocks(message).filter(
              (block) => block.type === "reasoning",
            )
          : [];
      if (reasoning.length && run)
        appendProcess({ ...message, content_blocks: reasoning }, run);
      const display = reasoning.length
        ? {
            ...message,
            content_blocks: conversationBlocks(message).filter(
              (block) => block.type !== "reasoning",
            ),
          }
        : message;
      process = undefined;
      const previous = sections.at(-1);
      // Keep each confirmed answer and its snapshot together, even across resumed generations.
      if (answer && run) {
        sections.push({
          kind: "delivery",
          key: text(message.id),
          messages: [display],
          run,
          receipt: answer,
        });
      } else if (previous?.kind === "messages") {
        previous.messages.push(display);
      } else {
        sections.push({
          kind: "messages",
          key: text(message.id),
          messages: [display],
        });
      }
    }
    if (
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
      sections.push({ kind: "outcome", key: `outcome:${id}`, run });
      process = undefined;
    }
  }
  return sections;
}
