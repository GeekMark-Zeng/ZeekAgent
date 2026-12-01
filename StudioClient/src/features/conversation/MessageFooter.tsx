import type { ReactNode } from "react";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { number, records, text, type RecordValue } from "../../state/records";
import { IconButton } from "../../ui";
import { CopyTextButton } from "../shared/CopyTextButton";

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

export function MessageFooter({ message, children, pending }: {
  message: RecordValue; children?: ReactNode; pending?: boolean;
}) {
  const { openAction } = useClient();
  const user = message.role === "user";
  const content = records(message.content_blocks)
    .filter((block) => block.type === "text")
    .map((block) => text(block.text))
    .join("\n\n");
  const canFork =
    message.role === "assistant" &&
    message.status === "completed" &&
    !!message.id &&
    !!message.session_id &&
    !records(message.content_blocks).some(
      (block) => block.type === "tool_call" || block.type === "tool_result",
    ) &&
    !!content.trim();
  if (!user && !canFork) return null;
  return (
    <footer className="message-footer">
      {children}
      {user && !pending && <MessageTime instant={text(message.created_at)} />}
      {user && !pending && <CopyTextButton content={content} label="Copy message" />}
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
