import { memo, type ReactNode } from "react";
import { usePreferences } from "../../preferences";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { number, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { CopyTextButton } from "../shared/CopyTextButton";
import { AssignmentDetails, instructionHeading } from "../shared/WorkspaceInstruction";
import { CoordinationAttribution } from "./CoordinationAttribution";
import { forwardedInputId } from "../../../../../packages/client-core/conversation/steering-messages";

const clocks = new Map<string, Intl.DateTimeFormat>();

export const MessageTime = memo(function MessageTime({ instant }: { instant?: string }) {
  const { preferences } = usePreferences();
  const date = instant ? new Date(instant) : null;
  if (!date || !Number.isFinite(date.getTime())) return null;
  let clock = clocks.get(preferences.language);
  if (!clock) {
    clock = new Intl.DateTimeFormat(preferences.language, {
      hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
    clocks.set(preferences.language, clock);
  }
  const full = date.toLocaleString(preferences.language);
  return (
    <time dateTime={instant} data-no-i18n aria-label={full} data-tooltip={full}>
      {clock.format(date)}
    </time>
  );
});

export function MessageFooter({ message, children, pending, instruction }: {
  message: RecordValue; children?: ReactNode; pending?: boolean; instruction?: RecordValue;
}) {
  const { openAction } = useClient();
  const t = useTranslation();
  const outgoing = message.role === "user" || message.role === "coordinator";
  const dispatch = instruction ?? (message.role === "coordinator" ? message : undefined);
  const sender = dispatch ?? (forwardedInputId(message) ? message : undefined);
  const blocks = records(message.content_blocks);
  const lines = blocks
    .filter((block) => block.type === "text")
    .map((block) => text(block.text));
  const content = lines.join("\n\n");
  const canFork =
    message.role === "assistant" &&
    message.status === "completed" &&
    !!message.id &&
    !!message.session_id &&
    !blocks.some(
      (block) => block.type === "tool_call" || block.type === "tool_result",
    ) &&
    !!content.trim();
  const assistantTime = message.role === "assistant" && message.status === "completed" &&
    !!text(message.created_at) && blocks.some(
      block => ["text", "image", "artifact"].includes(text(block.type)),
    );
  if (!outgoing && !canFork && !assistantTime && !children) return null;
  const command = instruction ? records(instruction.content_blocks)
    .filter(block => block.type === "text").map(block => text(block.text)).join("\n\n") : content;
  const bubbleText = message.role === "coordinator"
    ? lines.map(line => instructionHeading(line) || line).join("\n\n") : content;
  // Keep the receipt addressable for exact-message navigation even when the excerpt is the visible bubble.
  const anchor = instruction ? {
    "data-message-id": text(instruction.id), "data-message-role": "coordinator",
    "data-message-version": number(instruction.version), "data-message-digest": text(instruction.content_digest),
    tabIndex: -1,
  } : {};
  return (
    <footer className="message-footer">
      {children}
      {outgoing && (sender ? (
        <span className="dispatch-message-meta" {...anchor}>
          {dispatch && !!command.trim() && command.trim() !== bubbleText.trim() && (
            <AssignmentDetails value={command} />
          )}
          <CoordinationAttribution message={sender} />
        </span>
      ) : <span className="message-sender">{t("You")}</span>)}
      {!pending && <MessageTime instant={text(message.created_at)} />}
      {outgoing && !pending && <CopyTextButton content={bubbleText} label="Copy message" />}
      {canFork && (
        <IconButton
          icon="fork"
          label="Fork from message"
          onClick={() =>
            openAction({
              operation: "previewFork",
              options: { path: { session_id: text(message.session_id) } },
              initial: {
                message_id: message.id,
                expected_message_version: number(message.version, 1),
              },
            })
          }
        />
      )}
    </footer>
  );
}
