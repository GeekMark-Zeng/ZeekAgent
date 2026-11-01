import { useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import { IconButton } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import { agentExecutionStatus } from "./agent-execution-status";
import {
  childContextInvocations,
  contextAgentName,
  mainContextInvocation,
} from "./context-owners";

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
                <svg
                  className="agent-menu-spinner"
                  viewBox="0 0 16 16"
                  width="16"
                  height="16"
                  fill="none"
                  role="progressbar"
                  aria-label={t(status.label)}
                >
                  <circle
                    cx="8"
                    cy="8"
                    r="6"
                    stroke="currentColor"
                    strokeOpacity="0.25"
                    strokeWidth="2"
                  />
                  <path
                    d="M8 2a6 6 0 0 1 6 6"
                    stroke="currentColor"
                    strokeWidth="2"
                    strokeLinecap="round"
                  />
                </svg>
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
