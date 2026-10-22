import { Fragment, type ReactNode } from "react";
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

export function ConversationTimeline({
  messages,
  invocations,
  run,
  session,
  activeTools,
  renderAgents,
  renderUnassignedAgents,
}: {
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  run: RecordValue;
  session: RecordValue;
  activeTools: ServiceEvent[];
  renderAgents?: (runId: string) => ReactNode;
  renderUnassignedAgents?: (knownRuns: ReadonlySet<string>) => ReactNode;
}) {
  const t = useTranslation();
  const { runs, failed, retry } = useConversationRuns(
    messages,
    run,
    !!session.id,
  );
  const sections = executionSections(messages, runs, invocations);
  const folded = new Set(
    sections.flatMap((section) =>
      section.kind === "process" ? [text(section.run.id)] : [],
    ),
  );
  return (
    <>
      {sections.map((entry) =>
        entry.kind === "messages" ? (
          <CompactConversationMessages
            key={entry.key}
            messages={entry.messages}
            activeTools={activeTools}
          />
        ) : entry.kind === "process" ? (
          <ExecutionProcess
            key={entry.key}
            id={entry.key}
            messages={entry.messages}
            run={entry.run}
            activeTools={activeTools}
          >
            {entry.last && renderAgents?.(text(entry.run.id))}
          </ExecutionProcess>
        ) : (
          <Fragment key={entry.key}>
            {entry.delivery && <DeliveredFiles delivery={entry.delivery} />}
            {(!entry.delivery || !folded.has(text(entry.run.id))) && (
              <RunCompletion run={entry.run} />
            )}
            {entry.run.id !== run.id && <RunFailureNotice run={entry.run} />}
          </Fragment>
        ),
      )}
      {runs
        .filter((item) => !folded.has(text(item.id)))
        .map((item) => (
          <Fragment key={`agents:${item.id}`}>
            {renderAgents?.(text(item.id))}
          </Fragment>
        ))}
      {renderUnassignedAgents?.(new Set(runs.map((item) => text(item.id))))}
      {failed && (
        <button className="link-button" onClick={retry}>
          {t("Retry loading run history")}
        </button>
      )}
    </>
  );
}
