import { Fragment } from "react";
import type { DeliveryChange } from "../changes/use-change-overview";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { RunCompletion } from "./RunDuration";
import { useConversationRuns } from "./use-conversation-runs";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { executionSections, incompleteResponse } from "../../../../../packages/client-core/conversation/execution-presentation";
import { ExecutionProcess } from "./ExecutionProcess";
import { DeliveredFiles } from "./DeliveredFiles";
import { ReviewOutcome, RunFailureNotice } from "./RunFailureNotice";
import { ConversationLoading } from "./ConversationLoading";
import type { LiveActivity } from "../../../../../packages/client-core/conversation/conversation-activity";

export function ConversationTimeline({
  messages,
  invocations,
  run,
  session,
  activeTools,
  streamState,
  liveActivity,
  onOpenChange,
}: {
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  run: RecordValue;
  session: RecordValue;
  activeTools: ServiceEvent[];
  streamState?: string;
  liveActivity?: LiveActivity;
  onOpenChange?: (change: DeliveryChange) => void;
}) {
  const t = useTranslation();
  const { runs, failed, retry, ready } = useConversationRuns(
    messages,
    run,
    text(session.id),
  );
  if (!ready)
    return (
      <ConversationLoading
        error={failed ? t("Unable to load run history.") : undefined}
        onRetry={retry}
      />
    );
  const sections = executionSections(messages, runs, invocations);
  // Live activity belongs only to the current tail, never a completed task section.
  if (liveActivity && sections.at(-1)?.kind !== "messages")
    sections.push({ kind: "messages", key: liveActivity.key, messages: [] });
  return (
    <>
      {sections.map((entry, index) =>
        entry.kind === "messages" || entry.kind === "delivery" ? (
          <CompactConversationMessages
            key={entry.key}
            messages={entry.messages}
            activeTools={activeTools}
            run={entry.kind === "delivery" ? entry.run : run}
            invocations={invocations}
            streamState={streamState}
            liveActivity={
              index === sections.length - 1 ? liveActivity : undefined
            }
            delivery={
              entry.kind === "delivery" && (
                <>
                  {entry.receipt.generation === entry.run.generation && <ReviewOutcome run={entry.run} />}
                  <DeliveredFiles
                    runId={text(entry.run.id)}
                    delivery={entry.receipt}
                    onOpenChange={onOpenChange}
                  />
                </>
              )
            }
          />
        ) : entry.kind === "process" ? (
          <ExecutionProcess
            key={entry.key}
            id={entry.key}
            messages={entry.messages}
            run={entry.run}
            last={entry.last}
            verificationIncomplete={entry.verificationIncomplete}
            activeTools={activeTools}
          />
        ) : (
          <Fragment key={entry.key}>
            {incompleteResponse(entry.run)
              ? <ReviewOutcome run={entry.run} />
              : <RunCompletion run={entry.run} />}
            {entry.run.id !== run.id && <RunFailureNotice run={entry.run} />}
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
