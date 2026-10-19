import { memo } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ToolCallCard } from "./ToolCallCard";
import { Badge } from "../../ui";
import { record, records, text, type RecordValue } from "../../state/records";
import { ArtifactPreview } from "./ArtifactPreview";
import { Localized } from "../../i18n";
import type { ServiceEvent } from "../../bridge/protocol";
import { messageToolIsRunning } from "./tool-presentation";
import { CompactToolDetails } from "./CompactToolDetails";
import { MessageFooter } from "./MessageFooter";
import { StageRecord, VerificationProgress } from "./StageRecord";
import type { MessageProgress } from "./message-progress";
const noTools: ServiceEvent[] = [];
export const MessageView = memo(function MessageView({
  message,
  activeTools = noTools,
  hideTools = false,
  toolDetails = false,
  progress,
}: {
  message: RecordValue;
  activeTools?: ServiceEvent[];
  hideTools?: boolean;
  toolDetails?: boolean;
  progress?: MessageProgress;
}) {
  const blocks = records(message.content_blocks).filter(
    (block) =>
      block.type !== "reasoning" &&
      !(hideTools && ["tool_call", "tool_result"].includes(text(block.type))),
  );
  if (!blocks.length) return null;
  const content = (
    <>
      {blocks.map((block, index) => (
        <div key={text(block.block_id) || index}>
          {message.role === "user" &&
            record(block.data).kind === "question_answer" && (
              <blockquote className="answered-question">
                <MarkdownMessage text={text(record(block.data).prompt)} />
              </blockquote>
            )}
          {message.role === "assistant" &&
          record(block.data).kind === "verification_summary" ? (
            <VerificationProgress block={block} />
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
      >
        <div className="message-content">
          {message.role !== "user" &&
            ["failed", "superseded"].includes(text(message.status)) && (
              <header>
                <Badge>{text(message.status)}</Badge>
              </header>
            )}
          {progress?.collapsed ? (
            <StageRecord label={progress.label}>{content}</StageRecord>
          ) : (
            <>
              {progress && <p className="muted small">{progress.label}</p>}
              {content}
            </>
          )}
        </div>
        <MessageFooter message={message} />
      </article>
    </Localized>
  );
});
