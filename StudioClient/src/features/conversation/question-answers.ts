import { record, records, text, type RecordValue } from "../../../packages/client-core/records";

export function withQuestionAnswers(
  messages: RecordValue[],
  questions: RecordValue[],
  inputs: RecordValue[],
): RecordValue[] {
  const answers = new Map(
    inputs
      .filter((input) => input.kind === "answer")
      .map((input) => [text(input.id), input]),
  );
  const questionsById = new Map(
    questions.map((question) => [text(question.id), question]),
  );
  const annotate = (blocks: unknown, answer: RecordValue) =>
    records(blocks).map((block, index) =>
      index === 0 && block.type === "text"
        ? {
            ...block,
            data: {
              ...record(block.data),
              kind: "question_answer",
              question_id: answer.question_id,
              ...(text(
                record(
                  questionsById.get(text(answer.question_id))?.input_schema,
                )["x-zeek-decision"],
              )
                ? {
                    decision_kind: text(
                      record(
                        questionsById.get(text(answer.question_id))
                          ?.input_schema,
                      )["x-zeek-decision"],
                    ),
                  }
                : {}),
              prompt:
                text(questionsById.get(text(answer.question_id))?.prompt) ||
                text(record(block.data).prompt),
            },
          }
        : block,
    );
  const visible = messages.map((message) => {
    const answer = (Array.isArray(message.source_ids) ? message.source_ids : [])
      .map((id) => answers.get(String(id)))
      .find(Boolean);
    if (!answer) return message;
    answers.delete(text(answer.id));
    return {
      ...message,
      content_blocks: annotate(message.content_blocks, answer),
    };
  });
  // These are saved inputs awaiting their canonical message event, not optimistic drafts.
  for (const answer of answers.values()) {
    if (!["pending", "applied"].includes(text(answer.status))) continue;
    visible.push({
      id: `input:${text(answer.id)}`,
      role: "user",
      status: "completed",
      created_at: answer.created_at,
      source_ids: [answer.id],
      content_blocks: annotate(record(answer.input).content_blocks, answer),
    });
  }
  return visible;
}
