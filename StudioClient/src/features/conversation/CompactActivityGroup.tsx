import { useState } from "react";
import type { ServiceEvent } from "../../bridge/protocol";
import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { ActivityIndicator } from "./ActivityIndicator";
import { MessageView } from "./MessageView";
import type {
  ActivityGroup,
  ActivityStep,
  ToolActivity,
} from "./conversation-activity";
import { ReasoningActivity, ReasoningDetails } from "./ReasoningActivity";
import { toolPresentation } from "./tool-presentation";
import "./compact-activity.css";

type Pending = (message: RecordValue) => boolean;

function operationRunning(operation: ToolActivity, pending: Pending) {
  return (
    !!operation.call && !operation.result && pending(operation.call.message)
  );
}

function operationPresentation(operation: ToolActivity) {
  const source = operation.call || operation.result!;
  return toolPresentation(
    text(source.block.tool_name) ||
      (operation.call ? "Tool call" : "Tool result"),
  );
}

function stepPresentation(
  step: ActivityStep,
): ReturnType<typeof toolPresentation> {
  return step.kind === "tool"
    ? operationPresentation(step.operation)
    : ["Thinking", "sparkle"];
}

function stepMessage(step: ActivityStep) {
  return step.kind === "tool"
    ? (step.operation.call || step.operation.result!).message
    : step.message;
}

function stepRunning(step: ActivityStep, pending: Pending) {
  if (step.kind === "tool") return operationRunning(step.operation, pending);
  return (
    step.message.status === "streaming" &&
    pending(step.message) &&
    records(step.message.content_blocks).at(-1)?.block_id ===
      step.block.block_id
  );
}

function OperationDetails({
  operation,
  activeTools,
}: {
  operation: ToolActivity;
  activeTools: ServiceEvent[];
}) {
  return (
    <div className="compact-operation-detail">
      {[operation.call, operation.result].flatMap((item, index) =>
        item
          ? [
              <MessageView
                key={`${text(item.message.id)}:${index}`}
                message={{ ...item.message, content_blocks: [item.block] }}
                activeTools={activeTools}
                toolDetails
              />,
            ]
          : [],
      )}
    </div>
  );
}

function CompactOperation({
  operation,
  activeTools,
  pending,
}: {
  operation: ToolActivity;
  activeTools: ServiceEvent[];
  pending: Pending;
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const [label, icon] = operationPresentation(operation);
  return (
    <div className="compact-operation">
      <button
        className="compact-operation-toggle"
        type="button"
        aria-label={t(label)}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        {operationRunning(operation, pending) ? (
          <ActivityIndicator tool />
        ) : (
          <Glyph name={icon} size={14} />
        )}
        <span className="compact-activity-name">{t(label)}</span>
        <Glyph name={expanded ? "caret" : "chevron"} size={12} />
      </button>
      {expanded && (
        <OperationDetails operation={operation} activeTools={activeTools} />
      )}
    </div>
  );
}

export function CompactActivityGroup({
  group,
  activeTools = [],
  pending = (message) => message.status === "streaming",
}: {
  group: ActivityGroup;
  activeTools?: ServiceEvent[];
  pending?: Pending;
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const single = group.items.length === 1 ? group.items[0] : undefined;
  const settled =
    group.closed || !group.items.some((item) => pending(stepMessage(item)));
  const isPending: Pending = (message) => !settled && pending(message);
  const last = group.items.at(-1)!;
  const current = settled
    ? last
    : [...group.items].reverse().find((item) => stepRunning(item, isPending)) ||
      last;
  const names = group.operations
    .slice(0, 3)
    .map((operation) => t(operationPresentation(operation)[0]));
  const running =
    !settled && group.items.some((item) => stepRunning(item, isPending));
  const thinking = current.kind === "reasoning" && running;
  const label = settled
    ? (names.join(", ") || t("Thinking")) +
      (group.operations.length > 3 ? ", ..." : "")
    : thinking
      ? t("Thinking...")
      : t(stepPresentation(current)[0]);
  const icon = settled
    ? group.operations.length
      ? operationPresentation(group.operations[0])[1]
      : "sparkle"
    : stepPresentation(current)[1];
  return (
    <section className="compact-activity" aria-busy={running}>
      <button
        type="button"
        className="compact-activity-toggle"
        aria-label={
          single?.kind === "reasoning"
            ? label
            : `${t("Tool activity")}: ${label}`
        }
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        {running && !thinking ? (
          <ActivityIndicator tool />
        ) : (
          <Glyph name={icon} size={14} />
        )}
        <span
          className={`compact-activity-name${thinking ? " thinking-shimmer" : ""}`}
        >
          {label}
        </span>
        <Glyph name={expanded ? "caret" : "chevron"} size={13} />
      </button>
      {expanded &&
        (single?.kind === "reasoning" ? (
          <ReasoningDetails
            message={single.message}
            block={single.block}
            active={running}
          />
        ) : single?.kind === "tool" ? (
          <OperationDetails
            operation={single.operation}
            activeTools={activeTools}
          />
        ) : (
          <div className="compact-activity-body">
            {group.items.map((item) =>
              item.kind === "tool" ? (
                <CompactOperation
                  key={item.key}
                  operation={item.operation}
                  activeTools={activeTools}
                  pending={isPending}
                />
              ) : (
                <ReasoningActivity
                  key={item.key}
                  message={item.message}
                  block={item.block}
                  active={stepRunning(item, isPending)}
                />
              ),
            )}
          </div>
        ))}
    </section>
  );
}
