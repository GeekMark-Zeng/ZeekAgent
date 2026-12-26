import { useState } from "react";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { MessageView } from "./MessageView";
import { ActivityLabel, ActivityStatus } from "./ActivityStatus";
import type {
  ActivityGroup,
  ActivityStep,
  ToolActivity,
} from "../../../../../packages/client-core/conversation/conversation-activity";
import { ReasoningActivity, ReasoningDetails } from "./ReasoningActivity";
import { toolPresentation } from "./tool-presentation";
import { toolResultPresentation } from "../../../../../packages/client-core/conversation/tool-result-status";
import { retryLabel, retryNotice } from "../../../../../packages/client-core/conversation/retry-activity";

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
    source.block,
  );
}

function stepPresentation(
  step: ActivityStep,
): ReturnType<typeof toolPresentation> {
  return step.kind === "tool"
    ? operationPresentation(step.operation)
    : step.kind === "retry"
      ? ["Retry service request", "refresh"]
      : ["Thinking", "sparkle"];
}

function stepMessage(step: ActivityStep) {
  return step.kind === "tool"
    ? (step.operation.call || step.operation.result!).message
    : step.message;
}

function stepRunning(step: ActivityStep, pending: Pending) {
  if (step.kind === "tool") return operationRunning(step.operation, pending);
  if (step.kind === "retry") return false;
  return (
    step.message.status === "streaming" &&
    pending(step.message) &&
    records(step.message.content_blocks).at(-1)?.block_id ===
      step.block.block_id
  );
}

function RetryActivity({
  step,
}: {
  step: Extract<ActivityStep, { kind: "retry" }>;
}) {
  const t = useTranslation();
  return (
    <div className="compact-operation-toggle">
      <Glyph name="refresh" size={14} />
      <span className="compact-activity-name">
        {retryLabel(retryNotice(step.message, step.block)!, t)}
      </span>
    </div>
  );
}

function OperationDetails({
  operation,
  activeTools,
}: {
  operation: ToolActivity;
  activeTools: ServiceEvent[];
}) {
  const t = useTranslation();
  const [showTechnical, setShowTechnical] = useState(false);
  const reason = operation.result ? toolResultPresentation(operation.result.block).reason : "";
  const details = (!reason || showTechnical) && [operation.call, operation.result].map(item => (
    item && <MessageView
      key={text(item.message.id) + ":" + text(item.block.type)}
      message={{ ...item.message, content_blocks: [item.block] }}
      activeTools={activeTools}
      toolDetails
    />
  ));
  return (
    <div className="compact-operation-detail">
      {reason ? <>
        <div className="compact-browser-failure" role="note" aria-label={t("Failure reason")}>
          <strong>{t("Failure reason")}</strong>
          <p>{t(reason)}</p>
        </div>
        <details className="compact-browser-receipt" onToggle={event => setShowTechnical(event.currentTarget.open)}>
          <summary>{t("Technical details")}</summary>
          {details}
        </details>
      </> : details}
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
  const running = operationRunning(operation, pending);
  return (
    <div className="compact-operation">
      <button
        className="compact-operation-toggle"
        type="button"
        aria-label={t(label)}
        aria-expanded={expanded}
        onClick={() => setExpanded((value) => !value)}
      >
        <Glyph name={icon} size={14} />
        <span
          className={`compact-activity-name${running ? " activity-loading" : ""}`}
        >
          {t(label)}
        </span>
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
  const live = group.live;
  const settled =
    group.closed || !group.items.some((item) => pending(stepMessage(item)));
  const isPending: Pending = (message) => !live && !settled && pending(message);
  const last = group.items.at(-1);
  const current = settled
    ? last
    : [...group.items].reverse().find((item) => stepRunning(item, isPending)) ||
      last;
  const named = group.items.filter((step) => step.kind !== "reasoning");
  const names = named.slice(0, 3).map((step) => t(stepPresentation(step)[0]));
  const running =
    live?.running ||
    (!settled && group.items.some((item) => stepRunning(item, isPending)));
  const thinking = !live && current?.kind === "reasoning" && running;
  const label = live
    ? live.label
    : single?.kind === "retry"
      ? retryLabel(retryNotice(single.message, single.block)!, t)
      : settled
        ? (names.join(", ") || t("Thinking")) +
          (named.length > 3 ? ", ..." : "")
        : thinking
          ? t("Thinking...")
          : current
            ? t(stepPresentation(current)[0])
            : "";
  const icon = settled
    ? group.operations.length
      ? operationPresentation(group.operations[0])[1]
      : "sparkle"
    : current
      ? stepPresentation(current)[1]
      : "refresh";
  const expandable = group.items.length > 0;
  if (live && !expandable) return <ActivityStatus label={label} running={live.running} icon={icon} />;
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
        aria-expanded={expandable ? expanded : undefined}
        disabled={!expandable}
        onClick={() => setExpanded((value) => !value)}
      >
        <Glyph name={icon} size={14} />
        <ActivityLabel label={label} running={running} live={!!live} />
        {expandable && (
          <Glyph name={expanded ? "caret" : "chevron"} size={13} />
        )}
      </button>
      {expanded &&
        expandable &&
        (single?.kind === "reasoning" ? (
          <ReasoningDetails
            message={single.message}
            block={single.block}
            active={stepRunning(single, isPending)}
          />
        ) : single?.kind === "tool" ? (
          <OperationDetails
            operation={single.operation}
            activeTools={activeTools}
          />
        ) : single?.kind === "retry" ? (
          <RetryActivity step={single} />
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
              ) : item.kind === "retry" ? (
                <RetryActivity key={item.key} step={item} />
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
