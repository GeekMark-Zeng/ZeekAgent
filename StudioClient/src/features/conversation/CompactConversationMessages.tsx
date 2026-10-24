import type { ServiceEvent } from "../../bridge/protocol";
import type { RecordValue } from "../../state/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";
import { MessageView } from "./MessageView";
import { ReasoningActivity } from "./ReasoningActivity";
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
    ) : entry.kind === "reasoning" ? (
      <ReasoningActivity
        key={entry.key}
        message={entry.message}
        block={entry.block}
        active={
          entry.message.status === "streaming" &&
          messageActivityPending(
            entry.message,
            run,
            invocations[String(entry.message.invocation_id)] || {},
            streamState,
            activeTools,
          ) &&
          (entry.message.content_blocks as RecordValue[]).at(-1)?.block_id ===
            entry.block.block_id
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
