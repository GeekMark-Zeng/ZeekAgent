import { useTranslation } from "../../../../../packages/design-system/i18n";
import { records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import type { ServiceEvent } from "../../../../../packages/client-sdk/protocol";
import type { LiveActivity } from "../../../../../packages/client-core/conversation/conversation-activity";
import { retryLabel } from "../../../../../packages/client-core/conversation/retry-activity";

export function useRunActivity({
  run,
  messages,
  invocations,
  streamState,
  invocationId = "",
  activeTools = [],
  tasks = [],
}: {
  run: RecordValue;
  messages: RecordValue[];
  invocations: Record<string, RecordValue>;
  streamState?: string;
  invocationId?: string;
  activeTools?: ServiceEvent[];
  tasks?: RecordValue[];
}): LiveActivity | undefined {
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
    return undefined;
  const owner = invocations[invocationId];
  if (
    invocationId &&
    (!owner ||
      owner.run_id !== run.id ||
      !["queued", "running"].includes(text(owner.status)))
  )
    return undefined;
  const row = telemetry.row;
  const fresh =
    telemetry.loaded &&
    !telemetry.error &&
    row.run_id === run.id &&
    text(row.invocation_id) === invocationId &&
    row.mode === "realtime" &&
    Date.now() - Date.parse(text(row.sampled_at)) <= 5000;
  const observedActivity = records([row.model_activity])[0];
  const activity =
    fresh &&
    ["waiting", "receiving", "retrying"].includes(text(observedActivity?.state))
      ? observedActivity
      : undefined;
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
  const awaitingChildren =
    !invocationId &&
    !activity &&
    (run.awaiting_children === true ||
      (phase?.phase === "verify" &&
        tasks.some(
          (task) =>
            task.run_id === run.id &&
            task.generation === run.generation &&
            task.managed_by === "verification" &&
            ["queued", "running"].includes(text(task.status)),
        )));
  if (
    !recovering &&
    !disconnected &&
    ((!retrying && (activeOutput || activeTool)) ||
      (retrying && activity.attempt_id && activeOutput))
  )
    return undefined;
  const label = recovering
    ? "Reconnecting to run updates"
    : disconnected
      ? "Run updates unavailable"
      : retrying
        ? retryLabel(activity, t, true)
        : run.status === "queued"
          ? "Queued for execution..."
          : activity?.state === "waiting"
            ? "Running..."
            : awaitingChildren
              ? "Waiting for sub-agent results..."
              : hasOutput
                ? "Running..."
                : phase?.phase === "intent"
                  ? "Analyzing task requirements..."
                  : phase?.phase === "context"
                    ? "Preparing task context..."
                    : phase?.phase === "execute"
                      ? "Preparing the first execution step..."
                      : "Preparing task...";
  const ownerId =
    invocationId ||
    text(activity?.invocation_id) ||
    text(
      [...scoped].reverse().find((message) => {
        const invocation = invocations[text(message.invocation_id)];
        return (
          invocation && !invocation.parent_id && invocation.kind !== "subagent"
        );
      })?.invocation_id,
    );
  return {
    key: `live:${run.id}:${invocationId}`,
    label: retrying && !recovering && !disconnected ? label : t(label),
    running: !disconnected,
    turnId: text(run.turn_id),
    invocationId: ownerId,
  };
}
