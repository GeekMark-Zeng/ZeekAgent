import type { ServiceEvent } from "../../bridge/protocol";
import type { RecordValue } from "../../state/records";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";
import { MessageView } from "./MessageView";
import { messageProgress } from "./message-progress";

export function CompactConversationMessages({
  messages,
  activeTools,
  run,
}: {
  messages: RecordValue[];
  activeTools: ServiceEvent[];
  run?: RecordValue;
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
        progress={messageProgress(entry.message, run)}
        hideTools
        activeTools={activeTools}
      />
    ) : null,
  );
}
