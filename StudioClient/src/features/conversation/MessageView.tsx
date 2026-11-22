import { memo } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ToolCallCard } from "./ToolCallCard";
import { Badge } from "../../ui";
import { record, text, type RecordValue } from "../../state/records";
import { ArtifactPreview } from "./ArtifactPreview";
import { Localized, useTranslation } from "../../i18n";
import type { ServiceEvent } from "../../bridge/protocol";
import { messageToolIsRunning } from "./tool-presentation";
import { CompactToolDetails } from "./CompactToolDetails";
import { MessageFooter } from "./MessageFooter";
import { conversationBlocks } from "./conversation-activity";
import { QuestionAnswer } from "./QuestionAnswer";
import { WorkspaceInstruction } from "../shared/WorkspaceInstruction";
import { CoordinationAttribution } from "./CoordinationAttribution";
import { isCoordinationExcerpt } from "./steering-messages";
const noTools: ServiceEvent[] = [];
export const MessageView = memo(function MessageView({
  message,
  activeTools = noTools,
  hideTools = false,
  toolDetails = false,
  visibleBlocks,
}: {
  message: RecordValue;
  activeTools?: ServiceEvent[];
  hideTools?: boolean;
  toolDetails?: boolean;
  visibleBlocks?: RecordValue[];
}) {
  const t = useTranslation();
  const blocks = (visibleBlocks || conversationBlocks(message)).filter(
    (block) =>
      block.type !== "reasoning" &&
      !(hideTools && ["tool_call", "tool_result"].includes(text(block.type))),
  );
  if (!blocks.length) return null;
  const content = (
    <>
      {blocks.map((block, index) => (
        <div key={text(block.block_id) || index}>
          {block.type === "text" &&
          message.role === "user" &&
          record(block.data).kind === "question_answer" ? (
            <QuestionAnswer block={block} />
          ) : isCoordinationExcerpt(message, block) ? (
            <p className="message-source-excerpt" data-no-i18n>{text(block.text)}</p>
          ) : block.type === "text" &&
            record(block.data).kind === "agent_task_answer" &&
            record(block.data).source === "recorded_result" ? (
            <>
              <p className="muted small">
                {t("Result based on the recorded report")}
              </p>
              <p>{t(text(block.text))}</p>
            </>
          ) : block.type === "text" && message.role === "coordinator" ? (
            <WorkspaceInstruction value={text(block.text)} />
          ) : block.type === "text" ? (
            <MarkdownMessage
              text={text(block.text)}
              streaming={
                message.status === "streaming" && index === blocks.length - 1
              }
            />
          ) : block.type === "image" || block.type === "artifact" ? (
            <ArtifactPreview
              id={text(block.artifact_id)}
              image={block.type === "image"}
            />
          ) : toolDetails ? (
            <CompactToolDetails block={block} />
          ) : (
            <ToolCallCard
              block={block}
              streaming={message.status === "streaming"}
              running={messageToolIsRunning(message, block, activeTools)}
            />
          )}
        </div>
      ))}
    </>
  );
  return (
    <Localized>
      <article
        className={`message ${text(message.role)}`}
        aria-busy={message.status === "streaming"}
        data-message-id={text(message.id)}
        data-message-role={text(message.role)}
        data-message-version={typeof message.version === "number" ? message.version : undefined}
        data-message-digest={text(message.content_digest)}
        tabIndex={-1}
      >
        <div className="message-content">
          {message.role === "coordinator" && (
            <CoordinationAttribution message={message} />
          )}
          {!toolDetails &&
            message.role !== "user" &&
            ["failed", "superseded"].includes(text(message.status)) && (
              <header>
                <Badge>{text(message.status)}</Badge>
              </header>
            )}
          {content}
        </div>
        <MessageFooter message={message} />
      </article>
    </Localized>
  );
});
