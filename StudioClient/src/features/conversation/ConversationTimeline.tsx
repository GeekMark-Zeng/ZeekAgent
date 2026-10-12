import { Fragment } from "react";
import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import type { ServiceEvent } from "../../bridge/protocol";
import { MessageView } from "./MessageView";
import { PlanOutcome } from "./PlanOutcome";
import { RunCompletion } from "./RunDuration";
import { useConversationRuns } from "./use-conversation-runs";
import { planMessageAnchor } from "./plan-message-anchor";
import { CompactActivityGroup } from "./CompactActivityGroup";
import { conversationEntries } from "./conversation-activity";

export function ConversationTimeline({
  messages,
  invocations,
  run,
  session,
  activeTools,
  onRun,
}: {
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  run: RecordValue;
  session: RecordValue;
  activeTools: ServiceEvent[];
  onRun: (id: string) => void;
}) {
  const t = useTranslation();
  const { runs, failed, retry } = useConversationRuns(
    messages,
    run,
    !!session.id,
  );
  const plans = new Map<string, RecordValue[]>();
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
    const phase = records(item.phases).find(
      (phase) =>
        phase.phase === "plan" &&
        phase.status === "completed" &&
        (!phase.generation || phase.generation === item.generation),
    );
    if (!phase) continue;
    const anchor = planMessageAnchor(owned, phase);
    if (anchor) {
      const key = text(anchor.id);
      plans.set(key, [...(plans.get(key) || []), item]);
    }
  }
  return (
    <>
      {conversationEntries(
        messages,
        new Set([...plans.keys(), ...completed.keys()]),
      ).map((entry) =>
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
            activeTools={activeTools}
          />
        ) : (
          <Fragment key={entry.key}>
            {plans.get(entry.messageId)?.map((item) => (
              <PlanOutcome
                key={text(item.id)}
                run={item}
                session={session}
                onRun={onRun}
                allowBuild={item.id === run.id}
              />
            ))}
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
