import { Fragment } from "react";
import { useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import type { ServiceEvent } from "../../bridge/protocol";
import { MessageView } from "./MessageView";
import { RunCompletion } from "./RunDuration";
import { useConversationRuns } from "./use-conversation-runs";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";
import { messageProgress } from "./message-progress";

export function ConversationTimeline({
  messages,
  invocations,
  run,
  session,
  activeTools,
}: {
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  run: RecordValue;
  session: RecordValue;
  activeTools: ServiceEvent[];
}) {
  const t = useTranslation();
  const { runs, failed, retry } = useConversationRuns(
    messages,
    run,
    !!session.id,
  );
  const completed = new Map<string, RecordValue[]>();
  for (const item of runs) {
    const owned = messages.filter((message) => {
      const owner = invocations[text(message.invocation_id)];
      return owner
        ? owner.run_id === item.id
        : !!item.turn_id && message.turn_id === item.turn_id;
    });
    const last = owned.at(-1);
    if (!last) continue;
    if (["succeeded", "failed", "cancelled"].includes(text(item.status))) {
      const key = text(last.id);
      completed.set(key, [...(completed.get(key) || []), item]);
    }
  }
  return (
    <>
      {conversationEntries(messages, new Set(completed.keys())).map((entry) =>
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
            progress={messageProgress(
              entry.message,
              runs.find(
                (item) =>
                  item.id ===
                  invocations[text(entry.message.invocation_id)]?.run_id,
              ) || runs.find((item) => messageProgress(entry.message, item)),
            )}
            hideTools
            activeTools={activeTools}
          />
        ) : (
          <Fragment key={entry.key}>
            {completed.get(entry.messageId)?.map((item) => (
              <RunCompletion key={text(item.id)} run={item} />
            ))}
          </Fragment>
        ),
      )}
      {failed && (
        <button className="link-button" onClick={retry}>
          {t("Retry loading run history")}
        </button>
      )}
    </>
  );
}
