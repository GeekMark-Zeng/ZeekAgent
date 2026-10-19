import type { ServiceEvent } from "../../bridge/protocol";
import type { RecordValue } from "../../state/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";
import { MessageView } from "./MessageView";

export function CompactConversationMessages({
  messages,
  activeTools,
}: {
  messages: RecordValue[];
  activeTools: ServiceEvent[];
}) {
  return conversationEntries(messages).map((entry) =>
    entry.kind === "activity" ? (
      <CompactActivityGroup
        key={entry.key}
        group={entry}
        activeTools={activeTools}
      />
    ) : entry.kind === "message" ? (
      <MessageView
        key={entry.key}
        message={entry.message}
        hideTools
        activeTools={activeTools}
      />
    ) : null,
  );
}
