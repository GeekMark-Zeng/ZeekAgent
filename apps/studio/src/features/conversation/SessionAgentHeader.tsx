import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";
import { IconButton } from "../../../../../packages/design-system/ui";
import { MenuSelect } from "../shared/MenuSelect";
import { agentExecutionStatus } from "../../../../../packages/client-core/conversation/agent-execution-status";
import { RunningSpinner } from "./RunningSpinner";
import {
  childContextInvocations,
  contextAgentName,
  mainContextInvocation,
} from "../../../../../packages/client-core/conversation/context-owners";

export function SessionAgentHeader({
  invocations,
  selected = "",
  onSelect,
  tasks = [],
  run = {},
  connected = true,
  streamState,
}: {
  invocations: RecordValue[];
  selected?: string;
  onSelect: (id: string) => void;
  tasks?: RecordValue[];
  run?: RecordValue;
  connected?: boolean;
  streamState?: string;
}) {
  const t = useTranslation();
  const mainId = mainContextInvocation(invocations);
  const main = invocations.find((item) => item.id === mainId);
  const child = invocations.find((item) => item.id === selected);
  const agents = [
    { value: "main", label: t("Main Agent"), invocation: main },
    ...childContextInvocations(invocations).map((item) => ({
      value: text(item.id),
      label: contextAgentName(item),
      invocation: item,
    })),
  ];
  return (
    <div className="session-agent-header">
      {selected && (
        <IconButton
          icon="back"
          label="Back to main session"
          onClick={() => onSelect("")}
        />
      )}
      <h2 data-no-i18n>
        {selected
          ? child
            ? contextAgentName(child)
            : t("Agent")
          : t("Main session")}
      </h2>
      <MenuSelect
        label="Agent list"
        triggerLabel="Agent list"
        value={selected || "main"}
        icon="users"
        className="session-agent-menu"
        panelWidth={300}
        showHeading={false}
        options={agents.map(({ value, label, invocation }) => {
          const task = tasks.find(
            (item) => item.invocation_id === invocation?.id,
          );
          const owner =
            value === "main" && run.id && text(run.status)
              ? {
                  ...invocation,
                  run_id: run.id,
                  status: run.status,
                  generation: run.generation,
                }
              : invocation;
          const status = owner
            ? agentExecutionStatus(owner, task, run, connected, streamState)
            : { label: "Ready", indicator: "agent-idle" };
          return {
            value,
            label,
            description: t(status.label),
            leading:
              status.indicator === "agent-active" ? (
                <RunningSpinner
                  className="agent-menu-spinner"
                  label={t(status.label)}
                />
              ) : (
                <span
                  className={`agent-menu-indicator ${status.indicator}`}
                  aria-hidden="true"
                />
              ),
          };
        })}
        onChange={(id) => onSelect(id === "main" ? "" : id)}
      />
    </div>
  );
}
