import { Fragment } from "react";
import type { DeliveryChange } from "../changes/use-change-overview";
import { useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import type { ServiceEvent } from "../../bridge/protocol";
import { RunCompletion } from "./RunDuration";
import { useConversationRuns } from "./use-conversation-runs";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { executionSections } from "./execution-presentation";
import { ExecutionProcess } from "./ExecutionProcess";
import { DeliveredFiles } from "./DeliveredFiles";
import { RunFailureNotice } from "./RunFailureNotice";
import { ConversationLoading } from "./ConversationLoading";
import type { LiveActivity } from "./conversation-activity";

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
        entry.kind === "messages" ? (
          <Fragment key={entry.key}>
            {entry.verificationIncomplete && (
              <p className="delivery-verification-limit" role="note">
                {t("Verification incomplete")}
              </p>
            )}
            <CompactConversationMessages
              messages={entry.messages}
              activeTools={activeTools}
              run={run}
              invocations={invocations}
              streamState={streamState}
              liveActivity={
                index === sections.length - 1 ? liveActivity : undefined
              }
            />
          </Fragment>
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
            {entry.delivery && (
              <DeliveredFiles
                runId={text(entry.run.id)}
                delivery={entry.delivery}
                onOpenChange={onOpenChange}
              />
            )}
            {!entry.delivery && <RunCompletion run={entry.run} />}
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
