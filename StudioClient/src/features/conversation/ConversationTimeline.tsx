import { Fragment } from "react";
import { useTranslation } from "../../i18n";
import type { RecordValue } from "../../state/records";
import type { ServiceEvent } from "../../bridge/protocol";
import { RunCompletion } from "./RunDuration";
import { useConversationRuns } from "./use-conversation-runs";
import { CompactConversationMessages } from "./CompactConversationMessages";
import { executionSections } from "./execution-presentation";
import { ExecutionProcess } from "./ExecutionProcess";
import { DeliveredFiles } from "./DeliveredFiles";
import { RunFailureNotice } from "./RunFailureNotice";
import { ConversationLoading } from "./ConversationLoading";
import { RunActivity } from "./RunActivity";

export function ConversationTimeline({
  messages,
  invocations,
  run,
  session,
  activeTools,
  streamState,
}: {
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  run: RecordValue;
  session: RecordValue;
  activeTools: ServiceEvent[];
  streamState?: string;
}) {
  const t = useTranslation();
  const { runs, failed, retry, ready } = useConversationRuns(
    messages,
    run,
    !!session.id,
  );
  if (!ready)
    return (
      <ConversationLoading
        error={failed ? t("Unable to load run history.") : undefined}
        onRetry={retry}
      />
    );
  const sections = executionSections(messages, runs, invocations);
  return (
    <>
      {sections.map((entry) =>
        entry.kind === "messages" ? (
          <CompactConversationMessages
            key={entry.key}
            messages={entry.messages}
            activeTools={activeTools}
            run={run}
            invocations={invocations}
            streamState={streamState}
          />
        ) : entry.kind === "process" ? (
          <ExecutionProcess
            key={entry.key}
            id={entry.key}
            messages={entry.messages}
            run={entry.run}
            last={entry.last}
            activeTools={activeTools}
          />
        ) : (
          <Fragment key={entry.key}>
            {entry.delivery && <DeliveredFiles delivery={entry.delivery} />}
            {!entry.delivery && <RunCompletion run={entry.run} />}
            {entry.run.id !== run.id && <RunFailureNotice run={entry.run} />}
          </Fragment>
        ),
      )}
      <RunActivity
        run={run}
        messages={messages}
        invocations={invocations}
        streamState={streamState}
        activeTools={activeTools}
      />
      {failed && (
        <button className="link-button" onClick={retry}>
          {t("Retry loading run history")}
        </button>
      )}
    </>
  );
}
