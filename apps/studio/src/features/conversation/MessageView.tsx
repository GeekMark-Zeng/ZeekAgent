import { memo, type ReactNode } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ToolCallCard } from "./ToolCallCard";
import { Badge } from "../../../../../packages/design-system/ui";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { ArtifactPreview } from "./ArtifactPreview";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { messageToolIsRunning } from "./tool-presentation";
import { CompactToolDetails } from "./CompactToolDetails";
import { MessageFooter } from "./MessageFooter";
import { ConversationMessage } from "./ConversationMessage";
import { conversationBlocks } from "../../../../../packages/client-core/conversation/conversation-activity";
import { QuestionAnswer } from "./QuestionAnswer";
import { instructionHeading } from "../shared/WorkspaceInstruction";
import { isCoordinationExcerpt } from "../../../../../packages/client-core/conversation/steering-messages";
const noTools: ServiceEvent[] = [];
export const MessageView = memo(function MessageView({
  message,
  activeTools = noTools,
  hideTools = false,
  toolDetails = false,
  visibleBlocks,
  instruction,
  delivery,
  activity,
  hideFooter = false,
}: {
  message: RecordValue;
  activeTools?: ServiceEvent[];
  hideTools?: boolean;
  toolDetails?: boolean;
  visibleBlocks?: RecordValue[];
  instruction?: RecordValue;
  delivery?: ReactNode;
  activity?: ReactNode;
  hideFooter?: boolean;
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
            <p className="message-source-excerpt" data-no-i18n>
              {instructionHeading(text(block.text)) || text(block.text)}
            </p>
          ) : block.type === "text" ? (
            <MarkdownMessage
              text={text(block.text)}
              userInput={message.role === "user"}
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
    <ConversationMessage
      author={text(message.role)}
      className={message.role === "coordinator" ? "dispatch-bubble" : undefined}
      aria-busy={message.status === "streaming"}
      data-message-id={text(message.id)}
      data-message-version={typeof message.version === "number" ? message.version : undefined}
      data-message-digest={text(message.content_digest)}
      footer={!hideFooter && (
        <>
          {delivery}
          <MessageFooter message={message} instruction={instruction}>{activity}</MessageFooter>
        </>
      )}
    >
      {!toolDetails && message.role !== "user" && ["failed", "superseded"].includes(text(message.status)) && (
        <header><Badge>{text(message.status)}</Badge></header>
      )}
      {content}
    </ConversationMessage>
  );
});
