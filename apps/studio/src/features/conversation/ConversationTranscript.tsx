import type { DeliveryChange } from "../changes/use-change-overview";
import { useClient } from "../../state/client-context";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { CompactConversationMessages } from "./CompactConversationMessages";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { ConversationTimeline } from "./ConversationTimeline";
import { agentExecutionStatus } from "../../../../../packages/client-core/conversation/agent-execution-status";
import { AgentTaskOutput } from "./AgentTaskOutput";
import { useContextOwners } from "./ContextOwner";
import { contextAgentName } from "../../../../../packages/client-core/conversation/context-owners";
import { useRunActivity } from "./use-run-activity";

function nestedInvocation(invocation: RecordValue) {
  return !!invocation.parent_id || invocation.kind === "subagent";
}

function AgentStatus({
  label,
  indicator,
}: {
  label: string;
  indicator: string;
}) {
  const t = useTranslation();
  return (
    <>
      <span className={indicator} aria-hidden="true" />
      <span
        className={
          indicator === "agent-active" ? "activity-loading" : undefined
        }
      >
        {t(label)}
      </span>
    </>
  );
}

export function ConversationTranscript({
  messages,
  invocations,
  activeTools = [],
  run,
  session,
  onRun,
  onOpenChange,
  selectedInvocationId: selected = "",
  tasks = [],
  streamState,
}: {
  messages: RecordValue[];
  invocations: RecordValue[];
  activeTools?: ServiceEvent[];
  run: RecordValue;
  session?: RecordValue;
  onRun?: (id: string) => void;
  onOpenChange?: (change: DeliveryChange) => void;
  selectedInvocationId?: string;
  tasks?: RecordValue[];
  streamState?: string;
}) {
  const { connected } = useClient();
  const t = useTranslation();
  const { known, failed, retry } = useContextOwners(
    invocations,
    messages,
    selected,
  );
  const selectedInvocation = known[selected];
  const state = (item: RecordValue) => {
    const task = tasks.find((candidate) => candidate.invocation_id === item.id);
    return agentExecutionStatus(item, task, run, connected, streamState);
  };
  const visible = messages.filter((message) => {
    const id = text(message.invocation_id);
    if (selected) return id === selected;
    if (!id) return true;
    return !!known[id] && !nestedInvocation(known[id]);
  });
  const liveActivity = useRunActivity({
    run,
    messages: visible,
    invocations: known,
    streamState,
    invocationId: selected,
    activeTools,
    tasks,
  });
  return (
    <div className="conversation-transcript">
      <div
        role="region"
        aria-label={
          selected
            ? contextAgentName(selectedInvocation || {})
            : t("Main session")
        }
      >
        {selectedInvocation && (
          <div className="agent-output-heading">
            <AgentStatus {...state(selectedInvocation)} />
          </div>
        )}
        {selectedInvocation ? (
          <AgentTaskOutput
            key={text(selectedInvocation.id)}
            invocation={selectedInvocation}
            messages={visible}
            activeTools={activeTools}
            streamState={streamState}
            liveActivity={liveActivity}
          />
        ) : !selected && session && onRun ? (
          <ConversationTimeline
            onOpenChange={onOpenChange}
            messages={visible}
            invocations={known}
            run={run}
            session={session}
            activeTools={activeTools}
            streamState={streamState}
            liveActivity={liveActivity}
          />
        ) : (
          <CompactConversationMessages
            messages={visible}
            activeTools={activeTools}
            run={run}
            invocations={known}
            streamState={streamState}
            liveActivity={liveActivity}
          />
        )}
        {selected &&
          !liveActivity &&
          !visible.length &&
          !selectedInvocation?.structured_result &&
          selectedInvocation?.status !== "failed" && (
            <p className="muted small">{t("Waiting for agent output…")}</p>
          )}
        {failed && (
          <button className="link-button" onClick={retry}>
            {t("Retry loading agent messages")}
          </button>
        )}
      </div>
    </div>
  );
}
