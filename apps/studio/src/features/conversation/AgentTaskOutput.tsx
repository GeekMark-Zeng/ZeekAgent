import { MarkdownMessage } from "../../MarkdownMessage";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { RecordedTaskAnswer } from "./RecordedTaskAnswer";
import type { LiveActivity } from "../../../../../packages/client-core/conversation/conversation-activity";
import { ExecutionProcess } from "./ExecutionProcess";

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
  streamState,
  liveActivity,
}: {
  invocation: RecordValue;
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  streamState?: string;
  liveActivity?: LiveActivity;
}) {
  const t = useTranslation();
  const succeeded = invocation.status === "succeeded";
  const failed = invocation.status === "failed";
  const report = record(invocation.structured_result);
  const hasReport = Object.keys(report).length > 0;
  const answer = text(report.user_answer).trim();
  const prose = messages.filter((message) => !reportMessage(message));
  const settled =
    (succeeded && hasReport) || failed || invocation.status === "cancelled";
  const process = prose.filter(
    (message) =>
      !records(message.content_blocks).some(
        (block) => record(block.data).kind === "agent_task_answer",
      ),
  );
  return (
    <section className="agent-task-output">
      {settled && process.length > 0 && (
        <ExecutionProcess
          id={`agent:${invocation.id}:${invocation.generation}`}
          messages={process}
          run={invocation}
          activeTools={activeTools}
        />
      )}
      {succeeded && hasReport && (
        <p className="muted small">{t("Execution finished")}</p>
      )}
      {succeeded && hasReport ? (
        answer ? (
          <MarkdownMessage text={answer} />
        ) : (
          <RecordedTaskAnswer report={report} />
        )
      ) : failed || invocation.status === "cancelled" ? (
        <p role="alert">
          {text(invocation.summary) || t("The agent execution failed.")}
        </p>
      ) : (
        <CompactConversationMessages
          messages={prose}
          activeTools={activeTools}
          invocations={{ [text(invocation.id)]: invocation }}
          streamState={streamState}
          liveActivity={liveActivity}
        />
      )}
    </section>
  );
}
