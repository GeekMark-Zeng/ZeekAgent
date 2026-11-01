import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { request, subscribe } from "../bridge/channel-client";
import { useClient } from "./client-context";
import { RunProjection } from "./run-projection";
import { record, text } from "./records";
import { loadRunSnapshot } from "./run-snapshot";
export function useRunStream(runId: string) {
  const { api, connected, notice } = useClient();
  const projection = useMemo(() => new RunProjection(), [runId]);
  const view = useSyncExternalStore(projection.subscribe, projection.snapshot);
  const [streamState, setStreamState] = useState("idle");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!connected || !runId) return;
    let disposed = false;
    let unsubscribe = () => {};
    let recovering = false;
    const restore = async () => {
      if (recovering || disposed) return;
      recovering = true;
      unsubscribe();
      setStreamState("recovering");
      try {
        const snapshot = await loadRunSnapshot(api, runId);
        if (disposed) return;
        projection.restore(snapshot);
        api.refresh("listAgentTasks");
        unsubscribe = subscribe(
          { run_id: runId, after: text(snapshot.snapshot_cursor) },
          (event) => {
            if (disposed) return;
            if (event.type === "stream_state") {
              setStreamState(event.state);
              if (event.state === "reset_required") void restore();
              if (event.state === "failed")
                notice(
                  event.error?.message || "Unable to subscribe to this run.",
                );
              return;
            }
            const previousRun = projection.snapshot().run;
            if (
              event.type !== "stream_event" ||
              !projection.apply(event.event, event.cursor)
            )
              return;
            const type = event.event.type;
            const resumed =
              type === "run.status" &&
              event.event.payload.status === "running" &&
              (previousRun.status !== "running" ||
                (event.event.generation !== undefined &&
                  event.event.generation !== previousRun.generation));
            const snapshot = projection.snapshot();
            const restartedInvocation =
              type === "attempt.started" &&
              event.event.payload.kind === "graph" &&
              snapshot.run.status === "running" &&
              event.event.generation === snapshot.run.generation &&
              snapshot.invocations.some(
                (invocation) =>
                  invocation.id === event.event.invocation_id &&
                  ["cancelled", "failed", "paused"].includes(
                    text(invocation.status),
                  ),
              );
            if (
              ["run.status", "run.finished"].includes(type) &&
              ["paused", "failed"].includes(text(event.event.payload.status)) &&
              text(event.event.payload.reason)
            )
              notice(text(event.event.payload.reason));
            if (["run.status", "run.finished"].includes(type)) {
              // Status events carry a version, not the final elapsed time or full run.
              void api
                .read("getRun", { path: { run_id: runId } }, true)
                .then((run) => {
                  if (!disposed) projection.replaceRun(record(run));
                })
                .catch((error) => {
                  if (!disposed) notice(error.message);
                });
            }
            if (type === "message.completed" || type === "message.failed") {
              const id = text(event.event.payload.message_id);
              if (id)
                void request("getMessage", { path: { message_id: id } })
                  .then((response) => {
                    if (!disposed)
                      projection.replaceMessage(record(response.data));
                  })
                  .catch((error) => notice(error.message));
            }
            const refresh = (
              key: "approvals" | "questions" | "inputs" | "invocations",
              operation:
                | "listApprovals"
                | "listRunQuestions"
                | "listRunInputs"
                | "listInvocations",
            ) =>
              void api
                .list(
                  operation,
                  operation === "listApprovals"
                    ? { query: { run_id: runId } }
                    : { path: { run_id: runId } },
                )
                .then((rows) => {
                  if (!disposed) projection.replaceCollection(key, rows);
                })
                .catch((error) => notice(error.message));
            if (type.startsWith("approval."))
              refresh("approvals", "listApprovals");
            if (type.startsWith("input.")) {
              refresh("questions", "listRunQuestions");
              refresh("inputs", "listRunInputs");
            }
            if (
              type.startsWith("subagent.") ||
              type === "run.finished" ||
              type === "recovery.required" ||
              restartedInvocation ||
              (type === "run.status" &&
                (event.event.payload.status !== "running" || resumed))
            )
              refresh("invocations", "listInvocations");
          },
        );
      } catch (error) {
        if (!disposed) {
          setStreamState("failed");
          notice(error instanceof Error ? error.message : String(error));
        }
      } finally {
        recovering = false;
      }
    };
    void restore();
    return () => {
      disposed = true;
      unsubscribe();
      projection.dispose();
    };
  }, [api, runId, projection, connected, retry]);
  return {
    ...view,
    streamState: runId && !connected ? "disconnected" : streamState,
    retry: () => setRetry((value) => value + 1),
  };
}
