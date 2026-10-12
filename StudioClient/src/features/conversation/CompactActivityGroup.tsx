import { useState } from "react";
import type { ServiceEvent } from "../../bridge/protocol";
import { useTranslation } from "../../i18n";
import { record, text } from "../../state/records";
import { Glyph } from "../../ui";
import { ActivityIndicator } from "./ActivityIndicator";
import { MessageView } from "./MessageView";
import {
  activityFailed,
  type ActivityGroup,
  type ToolActivity,
} from "./conversation-activity";
import { messageToolIsRunning, toolPresentation } from "./tool-presentation";
import "./compact-activity.css";

function operationRunning(
  operation: ToolActivity,
  activeTools: ServiceEvent[],
) {
  return (
    !!operation.call &&
    !operation.result &&
    messageToolIsRunning(
      operation.call.message,
      operation.call.block,
      activeTools,
    )
  );
}

function operationPresentation(operation: ToolActivity) {
  const source = operation.call || operation.result!;
  return toolPresentation(
    text(source.block.tool_name) ||
      (operation.call ? "Tool call" : "Tool result"),
  );
}

function CompactOperation({
  operation,
  activeTools,
}: {
  operation: ToolActivity;
  activeTools: ServiceEvent[];
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const source = operation.call || operation.result!;
  const [label, icon] = operationPresentation(operation);
  const failed = activityFailed(operation);
  const running = operationRunning(operation, activeTools);
  const resultStatus = text(record(operation.result?.block.data).status);
  const status = failed
    ? "Failed"
    : running
      ? "Running"
      : operation.result
        ? ["success", "succeeded", "completed"].includes(resultStatus)
          ? "Succeeded"
          : "Result received"
        : source.message.status === "streaming"
          ? "Preparing"
          : "Requested";
  return (
    <div className={`compact-operation ${failed ? "failed" : ""}`}>
      <button
        className="compact-operation-toggle"
        type="button"
        aria-label={`${t(label)} · ${t(status)}`}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        {running ? <ActivityIndicator tool /> : <Glyph name={icon} size={14} />}
        <span className="compact-activity-name">{t(label)}</span>
        <span className="compact-operation-status">{t(status)}</span>
        <Glyph name={expanded ? "caret" : "chevron"} size={12} />
      </button>
      {expanded && (
        <div className="compact-operation-detail">
          {[operation.call, operation.result].flatMap((item, index) =>
            item
              ? [
                  <MessageView
                    key={`${text(item.message.id)}:${index}`}
                    message={{ ...item.message, content_blocks: [item.block] }}
                    toolDetails
                  />,
                ]
              : [],
          )}
        </div>
      )}
    </div>
  );
}

export function CompactActivityGroup({
  group,
  activeTools = [],
}: {
  group: ActivityGroup;
  activeTools?: ServiceEvent[];
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const labels = [
    ...new Set(
      group.operations.map((operation) =>
        t(operationPresentation(operation)[0]),
      ),
    ),
  ];
  const label = labels.join(", ");
  const failed = group.operations.filter(activityFailed).length;
  const running = group.operations.some((operation) =>
    operationRunning(operation, activeTools),
  );
  const icon = operationPresentation(group.operations[0])[1];
  return (
    <section
      className={`compact-activity ${failed ? "has-failure" : ""}`}
      aria-busy={running}
    >
      <button
        type="button"
        className="compact-activity-toggle"
        aria-label={`${t("Tool activity")}: ${label}`}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        {running ? <ActivityIndicator tool /> : <Glyph name={icon} size={14} />}
        <span className="compact-activity-name">{label}</span>
        {group.operations.length > 1 && (
          <span className="compact-activity-count" data-no-i18n>
            {group.operations.length}
          </span>
        )}
        {failed > 0 && (
          <span className="compact-activity-failures">
            <Glyph name="warning" size={13} />
            {t("Failed")} <span data-no-i18n>{failed}</span>
          </span>
        )}
        <Glyph name={expanded ? "caret" : "chevron"} size={13} />
      </button>
      {expanded && (
        <div className="compact-activity-body">
          {group.commentary.map((message) => (
            <MessageView key={text(message.id)} message={message} />
          ))}
          {group.operations.map((operation) => (
            <CompactOperation
              key={operation.key}
              operation={operation}
              activeTools={activeTools}
            />
          ))}
        </div>
      )}
    </section>
  );
}
