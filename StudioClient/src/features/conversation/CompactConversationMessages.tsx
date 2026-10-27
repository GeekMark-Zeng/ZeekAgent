import type { ServiceEvent } from "../../bridge/protocol";
import type { RecordValue } from "../../state/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";
import { MessageView } from "./MessageView";
import { messageActivityPending } from "./tool-presentation";

export function CompactConversationMessages({
  messages,
  activeTools,
  run = {},
  invocations = {},
  streamState,
}: {
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  run?: RecordValue;
  invocations?: Record<string, RecordValue>;
  streamState?: string;
}) {
  return conversationEntries(messages).map((entry) =>
    entry.kind === "activity" ? (
      <CompactActivityGroup
        key={entry.key}
        group={entry}
        activeTools={activeTools}
        pending={(message) =>
          messageActivityPending(
            message,
            run,
            invocations[String(message.invocation_id)] || {},
            streamState,
            activeTools,
          )
        }
      />
    ) : entry.kind === "message" ? (
      <MessageView
        key={entry.key}
        message={entry.message}
        visibleBlocks={entry.blocks}
        hideTools
        activeTools={activeTools}
      />
    ) : null,
  );
}
