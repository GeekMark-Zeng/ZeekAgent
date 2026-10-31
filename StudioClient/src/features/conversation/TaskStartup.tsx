import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import { ActivityIndicator } from "./ActivityIndicator";
import "./compact-activity.css";

export function TaskStartup({
  run,
  messages,
  invocations,
  streamState,
}: {
  run: RecordValue;
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  streamState?: string;
}) {
  const t = useTranslation();
  if (
    !run.id ||
    !run.turn_id ||
    !["queued", "running"].includes(text(run.status))
  )
    return null;
  const visible = messages.some(
    (message) =>
      message.turn_id === run.turn_id &&
      ["assistant", "tool"].includes(text(message.role)) &&
      invocations[text(message.invocation_id)]?.run_id === run.id &&
      records(message.content_blocks).some((block) =>
        block.type === "text"
          ? text(block.text).trim()
          : [
              "reasoning",
              "tool_call",
              "tool_result",
              "image",
              "artifact",
            ].includes(text(block.type)),
      ),
  );
  if (visible) return null;
  const phase = [...records(run.phases)]
    .reverse()
    .find(
      (item) => item.generation === run.generation && item.status === "started",
    );
  const recovering = ["reconnecting", "recovering"].includes(streamState || "");
  const disconnected = ["failed", "disconnected", "reset_required"].includes(
    streamState || "",
  );
  const label = recovering
    ? "Reconnecting to run updates"
    : disconnected
      ? "Run updates unavailable"
      : run.status === "queued"
        ? "Queued for execution..."
        : phase?.phase === "intent"
          ? "Analyzing task requirements..."
          : phase?.phase === "context"
            ? "Preparing task context..."
            : phase?.phase === "execute"
              ? "Preparing the first execution step..."
              : "Preparing task...";
  return (
    <div
      className="compact-activity task-startup"
      role="status"
      aria-label={t("Task startup")}
      aria-live="polite"
      aria-atomic="true"
    >
      {!disconnected && <ActivityIndicator />}
      <span>{t(label)}</span>
    </div>
  );
}
