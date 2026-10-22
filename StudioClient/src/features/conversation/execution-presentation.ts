import { record, records, text, type RecordValue } from "../../state/records";
import { conversationBlocks } from "./conversation-activity";
import { roundResult } from "./VerificationRoundResult";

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
  | { kind: "outcome"; key: string; run: RecordValue; delivery?: RecordValue };

/** Preserve user boundaries and use invocation ownership before any turn fallback. */
export function executionSections(
  messages: RecordValue[],
  runs: RecordValue[],
  invocations: Record<string, RecordValue>,
): TimelineSection[] {
  const byId = new Map(runs.map((run) => [text(run.id), run]));
  const byTurn = new Map<string, RecordValue[]>();
  for (const run of runs) {
    const turn = text(run.turn_id);
    byTurn.set(turn, [...(byTurn.get(turn) || []), run]);
  }
  const owner = (message: RecordValue) => {
    const result = roundResult(message);
    if (result?.run_id) return byId.get(text(result.run_id));
    const invocation = text(message.invocation_id);
    if (invocation) return byId.get(text(invocations[invocation]?.run_id));
    const candidates = byTurn.get(text(message.turn_id)) || [];
    return candidates.length === 1 ? candidates[0] : undefined;
  };
  const last = new Map<string, string>();
  const owned = new Map<string, RecordValue[]>();
  for (const message of messages) {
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
  const stopQuestions = new Set(
    messages
      .map((message) => text(roundResult(message)?.question_id))
      .filter(Boolean),
  );
  const sections: TimelineSection[] = [];
  const latestProcess = new Map<
    string,
    Extract<TimelineSection, { kind: "process" }>
  >();
  let process: Extract<TimelineSection, { kind: "process" }> | undefined;
  for (const message of messages) {
    const run = owner(message);
    const id = text(run?.id);
    const delivery = deliveries.get(id);
    const answer = confirmed
      .get(id)
      ?.find((item) => item.final_message_id === message.id);
    // Older finish decisions did not publish a separate result. Project their saved facts
    // before the user's answer, without fabricating a model reply or rewriting history.
    const decision =
      message.role === "user"
        ? records(message.content_blocks)
            .map((block) => record(block.data))
            .find((data) => data.decision_kind === "verification_incomplete")
        : undefined;
    if (decision && !stopQuestions.has(text(decision.question_id))) {
      sections.push({
        kind: "messages",
        key: `round:${message.id}`,
        messages: [
          {
            id: `round:${message.id}`,
            role: "assistant",
            status: "completed",
            content_blocks: [
              {
                type: "text",
                text: "Changes are saved, but required verification is incomplete.",
                data: {
                  kind: "verification_round_result",
                  question_id: decision.question_id,
                  reason: decision.prompt,
                },
              },
            ],
          },
        ],
      });
      process = undefined;
    }
    const finished =
      !!run &&
      !run.awaiting_children &&
      (!!delivery ||
        ["failed", "cancelled", "paused", "recovery_required"].includes(
          text(run.status),
        ));
    const foldable =
      finished && message.role !== "user" && !answer && !roundResult(message);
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
