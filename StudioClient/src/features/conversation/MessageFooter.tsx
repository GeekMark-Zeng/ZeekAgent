import type { ReactNode } from "react";
import { usePreferences } from "../../preferences";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, records, text, type RecordValue } from "../../state/records";
import { IconButton } from "../../ui";
import { CopyTextButton } from "../shared/CopyTextButton";
import { AssignmentDetails, instructionHeading } from "../shared/WorkspaceInstruction";
import { CoordinationAttribution } from "./CoordinationAttribution";
import { forwardedInputId } from "./steering-messages";

export function MessageTime({ instant }: { instant?: string }) {
  const { preferences } = usePreferences();
  const date = instant ? new Date(instant) : null;
  if (!date || !Number.isFinite(date.getTime())) return null;
  const full = date.toLocaleString(preferences.language);
  return (
    <time dateTime={instant} data-no-i18n aria-label={full} data-tooltip={full}>
      {date.toLocaleTimeString(preferences.language, { hour: "2-digit", minute: "2-digit" })}
    </time>
  );
}

export function MessageFooter({ message, children, pending, instruction }: {
  message: RecordValue; children?: ReactNode; pending?: boolean; instruction?: RecordValue;
}) {
  const { openAction } = useClient();
  const t = useTranslation();
  const outgoing = message.role === "user" || message.role === "coordinator";
  const dispatch = instruction ?? (message.role === "coordinator" ? message : undefined);
  const sender = dispatch ?? (forwardedInputId(message) ? message : undefined);
  const lines = records(message.content_blocks)
    .filter((block) => block.type === "text")
    .map((block) => text(block.text));
  const content = lines.join("\n\n");
  const canFork =
    message.role === "assistant" &&
    message.status === "completed" &&
    !!message.id &&
    !!message.session_id &&
    !records(message.content_blocks).some(
      (block) => block.type === "tool_call" || block.type === "tool_result",
    ) &&
    !!content.trim();
  if (!outgoing && !canFork) return null;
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
      {outgoing && !pending && <MessageTime instant={text(message.created_at)} />}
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
