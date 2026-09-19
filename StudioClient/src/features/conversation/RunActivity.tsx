import { Glyph } from "../../ui";
import { Localized } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";

export function RunActivity({
  run,
  messages,
  streamState,
}: {
  run: RecordValue;
  messages: RecordValue[];
  streamState?: string;
}) {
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
  const thinking =
    !uncertain &&
    status === "running" &&
    records(latest?.content_blocks).at(-1)?.type === "reasoning";
  return (
    <Localized>
      <div
        className="run-activity"
        role="status"
        aria-label="Agent activity"
        aria-atomic="true"
      >
        {active ? (
          <span className="run-activity-wave" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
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
        {thinking && <span className="thinking-indicator">Thinking...</span>}
      </div>
    </Localized>
  );
}
