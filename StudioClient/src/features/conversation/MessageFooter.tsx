import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { number, records, text, type RecordValue } from "../../state/records";
import { IconButton } from "../../ui";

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

export function MessageFooter({ message }: { message: RecordValue }) {
  const { openAction, notice } = useClient();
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
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      notice("Copied");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  return (
    <footer className="message-footer">
      {user && <MessageTime instant={text(message.created_at)} />}
      {user && (
        <IconButton
          icon="copy"
          label="Copy message"
          disabled={!content}
          onClick={() => void copy()}
        />
      )}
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
