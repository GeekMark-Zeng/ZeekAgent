import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { ActivityIndicator } from "./ActivityIndicator";
import type { ServiceEvent } from "../../bridge/protocol";
import "./compact-activity.css";

export function RunActivity({
  run,
  messages,
  invocations,
  streamState,
  invocationId = "",
  activeTools = [],
}: {
  run: RecordValue;
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  streamState?: string;
  invocationId?: string;
  activeTools?: ServiceEvent[];
}) {
  const t = useTranslation();
  const { connected } = useClient();
  // The existing output-rate widget polls this cache. This view adds no requests.
  const telemetry = useQuery(
    "getRunOutputRate",
    {
      path: { run_id: text(run.id) },
      ...(invocationId ? { query: { invocation_id: invocationId } } : {}),
    },
    false,
  );
  if (
    !run.id ||
    !run.turn_id ||
    !["queued", "running"].includes(text(run.status))
  )
    return null;
  const owner = invocations[invocationId];
  if (
    invocationId &&
    (!owner ||
      owner.run_id !== run.id ||
      !["queued", "running"].includes(text(owner.status)))
  )
    return null;
  const row = telemetry.row;
  const fresh =
    telemetry.loaded &&
    !telemetry.error &&
    row.run_id === run.id &&
    text(row.invocation_id) === invocationId &&
    row.mode === "realtime" &&
    Date.now() - Date.parse(text(row.sampled_at)) <= 5000;
  const activity = fresh ? records([row.model_activity])[0] : undefined;
  const scoped = messages.filter(
    (message) =>
      message.turn_id === run.turn_id &&
      (!invocationId || message.invocation_id === invocationId) &&
      invocations[text(message.invocation_id)]?.run_id === run.id,
  );
  const hasOutput = scoped.some(
    (message) =>
      ["assistant", "tool"].includes(text(message.role)) &&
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
  const activeOutput = scoped.some(
    (message) =>
      message.status === "streaming" &&
      (!activity?.attempt_id || message.attempt_id === activity.attempt_id) &&
      records(message.content_blocks).some(
        (block) =>
          ["reasoning", "tool_call"].includes(text(block.type)) ||
          (block.type === "text" && text(block.text).trim()),
      ),
  );
  const activeTool = activeTools.some(
    (event) =>
      event.run_id === run.id &&
      event.generation === run.generation &&
      event.payload.status === "running" &&
      (invocationId
        ? event.invocation_id === invocationId
        : invocations[event.invocation_id || ""]?.run_id === run.id &&
          !invocations[event.invocation_id || ""]?.parent_id &&
          invocations[event.invocation_id || ""]?.kind !== "subagent"),
  );
  const phase = [...records(run.phases)]
    .reverse()
    .find(
      (item) => item.generation === run.generation && item.status === "started",
    );
  const recovering = ["reconnecting", "recovering"].includes(streamState || "");
  const disconnected =
    !connected ||
    ["failed", "disconnected", "reset_required"].includes(streamState || "");
  const retrying =
    activity?.state === "retrying" &&
    Number.isInteger(activity.retry_attempt) &&
    Number.isInteger(activity.max_retries) &&
    Number(activity.retry_attempt) > 0 &&
    Number(activity.retry_attempt) <= Number(activity.max_retries);
  if (!recovering && !disconnected && !retrying && (activeOutput || activeTool))
    return null;
  const label = recovering
    ? "Reconnecting to run updates"
    : disconnected
      ? "Run updates unavailable"
      : retrying
        ? activity.reason === "timeout"
          ? "Service request timed out, retrying ({current}/{max})"
          : activity.reason === "connection"
            ? "Network connection failed, retrying ({current}/{max})"
            : activity.reason === "service_unavailable"
              ? "Service temporarily unavailable, retrying ({current}/{max})"
              : activity.reason === "rate_limited"
                ? "Service rate limit reached, retrying ({current}/{max})"
                : "Service request failed, retrying ({current}/{max})"
        : run.status === "queued"
          ? "Queued for execution..."
          : activity?.state === "waiting"
            ? "Waiting for model response..."
            : hasOutput
              ? "Running..."
              : phase?.phase === "intent"
                ? "Analyzing task requirements..."
                : phase?.phase === "context"
                  ? "Preparing task context..."
                  : phase?.phase === "execute"
                    ? "Preparing the first execution step..."
                    : "Preparing task...";
  return (
    <div
      className="compact-activity run-activity"
      role="status"
      aria-label={t("Run activity")}
      aria-live="polite"
      aria-atomic="true"
    >
      {!disconnected && <ActivityIndicator />}
      <span>
        {t(label)
          .replace("{current}", String(activity?.retry_attempt))
          .replace("{max}", String(activity?.max_retries))}
      </span>
    </div>
  );
}
