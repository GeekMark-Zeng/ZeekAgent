import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import { record, text, type RecordValue } from "../../state/records";

export function QuestionAnswer({ block }: { block: RecordValue }) {
  const t = useTranslation();
  const data = record(block.data);
  const verification = data.decision_kind === "verification_incomplete";
  const answer = text(block.text);
  return (
    <>
      <blockquote className="answered-question">
        {verification ? (
          <>
            <p>{t("Verification needs attention")}</p>
            <details>
              <summary>{t("Why verification stopped")}</summary>
              <MarkdownMessage text={text(data.prompt)} />
            </details>
          </>
        ) : (
          <MarkdownMessage text={text(data.prompt)} />
        )}
      </blockquote>
      <MarkdownMessage
        text={
          verification && answer === "Finish with the recorded limitations"
            ? t(answer)
            : answer
        }
      />
    </>
  );
}
