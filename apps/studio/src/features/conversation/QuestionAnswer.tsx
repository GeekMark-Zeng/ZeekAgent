import { MarkdownMessage } from "../../MarkdownMessage";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";

export function QuestionAnswer({ block }: { block: RecordValue }) {
  const data = record(block.data);
  const showPrompt =
    !data.decision_kind ||
    ["task_constraint", "implementation_stalled"].includes(
      text(data.decision_kind),
    );
  return (
    <>
      {showPrompt && text(data.prompt) && (
        <blockquote className="answered-question">
          <MarkdownMessage text={text(data.prompt)} />
        </blockquote>
      )}
      <MarkdownMessage text={text(block.text)} />
    </>
  );
}
