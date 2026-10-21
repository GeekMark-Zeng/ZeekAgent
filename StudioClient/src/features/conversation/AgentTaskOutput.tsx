import { MarkdownMessage } from "../../MarkdownMessage";
import type { ServiceEvent } from "../../bridge/protocol";
import { useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { RecordedTaskAnswer } from "./RecordedTaskAnswer";

function reportMessage(message: RecordValue) {
  if (message.role !== "assistant") return false;
  return records(message.content_blocks).some((block) => {
    if (block.type !== "text") return false;
    try {
      const value = record(JSON.parse(text(block.text)));
      return (
        typeof value.summary === "string" &&
        (typeof value.user_answer === "string" ||
          (typeof value.status === "string" &&
            (Array.isArray(value.criteria) || Array.isArray(value.findings))))
      );
    } catch {
      return false;
    }
  });
}

export function AgentTaskOutput({
  invocation,
  messages,
  activeTools,
}: {
  invocation: RecordValue;
  messages: RecordValue[];
  activeTools: ServiceEvent[];
}) {
  const t = useTranslation();
  const succeeded = invocation.status === "succeeded";
  const failed = invocation.status === "failed";
  const report = record(invocation.structured_result);
  const hasReport = Object.keys(report).length > 0;
  const answer = text(report.user_answer).trim();
  const prose = messages.filter((message) => !reportMessage(message));
  return (
    <section className="agent-task-output">
      {succeeded && hasReport && (
        <p className="muted small">{t("Execution finished")}</p>
      )}
      {succeeded && hasReport ? (
        answer ? (
          <MarkdownMessage text={answer} />
        ) : (
          <RecordedTaskAnswer report={report} />
        )
      ) : failed ? (
        <p role="alert">
          {text(invocation.summary) || t("The agent execution failed.")}
        </p>
      ) : (
        <CompactConversationMessages
          messages={prose}
          activeTools={activeTools}
        />
      )}
    </section>
  );
}
