import { Glyph } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import type { ServiceEvent } from "../../bridge/protocol";
import { ActivityIndicator } from "./ActivityIndicator";
import { currentTools, toolPresentation } from "./tool-presentation";
import { QueueDuration, RunDuration } from "./RunDuration";

export function RunActivity({
  run,
  messages,
  streamState,
  activeTools = [],
}: {
  run: RecordValue;
  messages: RecordValue[];
  streamState?: string;
  activeTools?: ServiceEvent[];
}) {
  const t = useTranslation();
  const labels: Record<string, string> = {
    queued: "Waiting to start",
    running: "Agent is running",
    waiting_approval: "Waiting for approval",
    waiting_input: "Waiting for your answer",
    paused: "Run paused",
    cancelling: "Stopping the agent",
    recovery_required: "Recovery required",
  };
  const status = text(run.status);
  if (!labels[status]) return null;
  const unavailable = ["disconnected", "failed"].includes(streamState || "");
  const reconnecting = ["reconnecting", "recovering"].includes(
    streamState || "",
  );
  const uncertain = unavailable || reconnecting;
  const active =
    !uncertain && ["queued", "running", "cancelling"].includes(status);
  const latest = messages
    .filter(
      (message) =>
        message.turn_id === run.turn_id && message.status === "streaming",
    )
    .at(-1);
  const tools = currentTools(run, activeTools, streamState);
  const phases: Record<string, string> = {
    context: "Preparing context",
    intent: "Understanding your request",
    execute: "Working",
    verify: "Verifying",
    repair: "Repairing",
  };
  const phase = records(run.phases)
    .filter(
      (item) => item.generation === run.generation && item.status === "started",
    )
    .at(-1);
  const detail =
    run.awaiting_children === true
      ? "Waiting for subagents"
      : tools.length > 1
        ? t("{count} tools running").replace("{count}", String(tools.length))
        : tools.length
          ? toolPresentation(text(tools[0].payload.tool_name))[0]
          : latest
            ? records(latest.content_blocks).at(-1)?.type === "tool_call"
              ? "Preparing tool call"
              : records(latest.content_blocks).at(-1)?.type === "reasoning"
                ? phases[text(phase?.phase)]
                : "Writing response"
            : phases[text(phase?.phase)];
  return (
    <Localized>
      <div
        className="run-activity"
        role="status"
        aria-label="Agent activity"
        aria-atomic="true"
      >
        {active ? (
          <ActivityIndicator tool={tools.length > 0} />
        ) : (
          <Glyph
            name={
              uncertain
                ? "plug"
                : status === "waiting_approval"
                  ? "shield"
                  : "pause"
            }
            size={15}
          />
        )}
        <strong>
          {unavailable
            ? "Run updates unavailable"
            : reconnecting
              ? "Reconnecting to run updates"
              : labels[status]}
        </strong>
        {!uncertain && status === "running" && detail && (
          <span className="thinking-indicator">{detail}</span>
        )}
        {status === "queued" ? (
          <QueueDuration run={run} ticking={!uncertain} />
        ) : (
          <RunDuration run={run} ticking={!uncertain && status === "running"} />
        )}
      </div>
    </Localized>
  );
}
