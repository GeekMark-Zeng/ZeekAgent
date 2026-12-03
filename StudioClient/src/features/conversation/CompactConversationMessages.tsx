import type { ServiceEvent } from "../../bridge/protocol";
import type { RecordValue } from "../../state/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import {
  conversationEntries,
  type LiveActivity,
} from "./conversation-activity";
import { MessageView } from "./MessageView";
import { messageActivityPending } from "./tool-presentation";

export function CompactConversationMessages({
  messages,
  activeTools,
  run = {},
  invocations = {},
  streamState,
  liveActivity,
}: {
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  run?: RecordValue;
  invocations?: Record<string, RecordValue>;
  streamState?: string;
  liveActivity?: LiveActivity;
}) {
  return conversationEntries(messages, undefined, liveActivity).map((entry) =>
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
        instruction={entry.instruction}
        visibleBlocks={entry.blocks}
        hideTools
        activeTools={activeTools}
      />
    ) : null,
  );
}
