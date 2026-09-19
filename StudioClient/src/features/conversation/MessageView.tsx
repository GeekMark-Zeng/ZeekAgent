import { memo } from "react";
import { MarkdownMessage } from "../../MarkdownMessage";
import { ToolCallCard } from "./ToolCallCard";
import { Badge, Glyph, IconButton } from "../../ui";
import { useClient } from "../../state/client-context";
import {
  record,
  records,
  text,
  versionHeaders,
  number,
  type RecordValue,
} from "../../state/records";
import { useQuery } from "../../state/queries";
import { request } from "../../bridge/channel-client";
import { ArtifactPreview } from "./ArtifactPreview";
import { Localized } from "../../i18n";
import type { ServiceEvent } from "../../bridge/protocol";
import { messageToolIsRunning } from "./tool-presentation";
const noTools: ServiceEvent[] = [];
export const MessageView = memo(function MessageView({
  message,
  activeTools = noTools,
}: {
  message: RecordValue;
  activeTools?: ServiceEvent[];
}) {
  const { api, openAction, notice } = useClient();
  const sessionId = text(message.session_id);
  const pins = useQuery(
    "getContextPins",
    { path: { session_id: sessionId } },
    !!sessionId,
  );
  const ids = Array.isArray(pins.row.requested_message_ids)
    ? pins.row.requested_message_ids
    : [];
  const pinned = ids.includes(message.id);
  const blocks = records(message.content_blocks).filter(
    (block) => block.type !== "reasoning",
  );
  const togglePin = async () => {
    try {
      await request("setContextPins", {
        path: { session_id: sessionId },
        headers: versionHeaders(pins.row, pins.response?.headers.etag),
        body: {
          message_ids: pinned
            ? ids.filter((id) => id !== message.id)
            : [...ids, message.id],
        },
      });
      api.refresh("getContextPins");
      api.refresh("getSessionContext");
    } catch (error) {
      notice(error instanceof Error ? error.message : String(error));
    }
  };
  if (!blocks.length && message.role === "assistant") return null;
  return (
    <Localized>
      <article
        className={`message ${text(message.role)}`}
        aria-busy={message.status === "streaming"}
        data-message-id={text(message.id)}
      >
        <div className={`avatar ${text(message.role)}`}>
          <Glyph
            name={
              message.role === "assistant"
                ? "logo"
                : message.role === "tool"
                  ? "terminal"
                  : "person"
            }
            size={21}
          />
        </div>
        <div className="message-content">
          <header>
            <strong>
              {message.role === "user"
                ? "You"
                : text(message.agent_name, "ZeekAgent")}
            </strong>
            <time>
              {text(message.created_at)
                ? new Date(text(message.created_at)).toLocaleTimeString([], {
                    hour: "2-digit",
                    minute: "2-digit",
                  })
                : ""}
            </time>
            {pinned && <Badge>Pinned</Badge>}
            {message.status === "streaming" && (
              <Badge tone="blue">Streaming</Badge>
            )}
            {["failed", "superseded"].includes(text(message.status)) && (
              <Badge>{text(message.status)}</Badge>
            )}
            <div className="message-actions">
              <IconButton
                icon="book"
                label={pinned ? "Unpin message" : "Pin message"}
                disabled={!pins.loaded}
                onClick={() => void togglePin()}
              />
              <IconButton
                icon="fork"
                label="Fork from message"
                onClick={() =>
                  openAction({
                    operation: "previewFork",
                    options: { path: { session_id: sessionId } },
                    initial: {
                      message_id: message.id,
                      expected_message_version: number(message.version, 1),
                    },
                  })
                }
              />
            </div>
          </header>
          {blocks.map((block, index) => (
            <div key={text(block.block_id) || index}>
              {block.type === "text" ? (
                <MarkdownMessage
                  text={text(block.text)}
                  streaming={
                    message.status === "streaming" &&
                    index === blocks.length - 1
                  }
                />
              ) : block.type === "image" || block.type === "artifact" ? (
                <ArtifactPreview
                  id={text(block.artifact_id)}
                  image={block.type === "image"}
                />
              ) : (
                <ToolCallCard
                  block={block}
                  streaming={message.status === "streaming"}
                  running={messageToolIsRunning(message, block, activeTools)}
                />
              )}
            </div>
          ))}
        </div>
      </article>
    </Localized>
  );
});
