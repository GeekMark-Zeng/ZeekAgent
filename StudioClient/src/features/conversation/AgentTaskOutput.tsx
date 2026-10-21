import { useId, useState } from "react";
import { CodeBlock, MarkdownMessage } from "../../MarkdownMessage";
import type { ServiceEvent } from "../../bridge/protocol";
import { useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import { CompactConversationMessages } from "./CompactConversationMessages";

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
  onChannelChange,
}: {
  invocation: RecordValue;
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  onChannelChange?: (channel: "answer" | "information") => void;
}) {
  const t = useTranslation();
  const id = useId();
  const [information, setInformation] = useState(false);
  const succeeded = invocation.status === "succeeded";
  const failed = invocation.status === "failed";
  const report = record(invocation.structured_result);
  const hasReport = Object.keys(report).length > 0;
  const answer = text(report.user_answer).trim();
  const { user_answer: _answer, ...evidence } = report;
  const prose = messages.filter((message) => !reportMessage(message));
  return (
    <section className="agent-task-output">
      {succeeded && hasReport && (
        <p className="muted small">{t("Execution finished")}</p>
      )}
      <div
        className="agent-output-channels"
        role="tablist"
        aria-label={t("Agent output channels")}
      >
        {[false, true].map((value) => (
          <button
            key={String(value)}
            id={`${id}-${value}`}
            role="tab"
            aria-selected={information === value}
            aria-controls={`${id}-panel`}
            onClick={() => {
              onChannelChange?.(value ? "information" : "answer");
              setInformation(value);
            }}
          >
            {t(value ? "Agent information" : "Answer")}
          </button>
        ))}
      </div>
      <div
        id={`${id}-panel`}
        role="tabpanel"
        aria-labelledby={`${id}-${information}`}
      >
        {information ? (
          <>
            <p className="muted small">
              {t(
                "Technical reports and execution history used for coordination. Check outcomes are separate from execution status.",
              )}
            </p>
            {hasReport && (
              <CodeBlock
                language="json"
                code={JSON.stringify(evidence, null, 2)}
              />
            )}
            <CompactConversationMessages
              messages={messages}
              activeTools={activeTools}
            />
          </>
        ) : succeeded && hasReport ? (
          answer ? (
            <MarkdownMessage text={answer} />
          ) : (
            <p className="muted">
              {t(
                "This record has no separate user answer. Its report and execution history are available in Agent information.",
              )}
            </p>
          )
        ) : failed ? (
          <p role="alert">
            {text(invocation.summary) ||
              t(
                "The agent execution failed. Open Agent information for the recorded details.",
              )}
          </p>
        ) : (
          <CompactConversationMessages
            messages={prose}
            activeTools={activeTools}
          />
        )}
      </div>
    </section>
  );
}
