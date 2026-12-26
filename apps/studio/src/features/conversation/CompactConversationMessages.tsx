import type { ReactNode } from "react";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import type { RecordValue } from "../../../../../packages/client-core/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import {
  conversationEntries,
  type LiveActivity,
} from "../../../../../packages/client-core/conversation/conversation-activity";
import { ActivityStatus } from "./ActivityStatus";
import { MessageView } from "./MessageView";
import { messageActivityPending } from "./tool-presentation";

export function CompactConversationMessages({
  messages,
  activeTools,
  run = {},
  invocations = {},
  streamState,
  liveActivity,
  delivery,
}: {
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  run?: RecordValue;
  invocations?: Record<string, RecordValue>;
  streamState?: string;
  liveActivity?: LiveActivity;
  delivery?: ReactNode;
}) {
  const entries = conversationEntries(messages, undefined, liveActivity);
  // An activity can split a delivered answer. Its files and actions belong to the last part.
  const finalPart = delivery ? entries.filter((entry) => entry.kind === "message").at(-1) : undefined;
  const tail = entries.at(-1);
  const preceding = entries.at(-2);
  const inline = !delivery && tail?.kind === "activity" && !tail.items.length && tail.live &&
    preceding?.kind === "message" && preceding.message.role === "assistant" &&
    preceding.message.status === "completed" && preceding.message.turn_id === tail.live.turnId &&
    (preceding.message.invocation_id || "") === tail.live.invocationId
    ? tail.live : undefined;
  return entries.map((entry) =>
    inline && entry === tail ? null :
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
        activity={inline && entry === preceding && <ActivityStatus label={inline.label} running={inline.running} />}
        delivery={delivery}
        hideFooter={!!finalPart && entry !== finalPart}
      />
    ) : null,
  );
}
