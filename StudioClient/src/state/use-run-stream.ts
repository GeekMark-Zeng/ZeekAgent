import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { request, subscribe } from "../bridge/channel-client";
import type { CoreApi } from "./api";
import { useClient } from "./client-context";
import { RunProjection } from "./run-projection";
import { number, record, text } from "./records";
import { loadRunSnapshot } from "./run-snapshot";

const collections = {
  approvals: "listApprovals",
  questions: "listRunQuestions",
  inputs: "listRunInputs",
  invocations: "listInvocations",
} as const;
type RunResource = "run" | keyof typeof collections;

// A burst needs at most one in-flight read and one outstanding refresh per resource.
function streamRefresh(
  api: CoreApi, runId: string, projection: RunProjection, signal: AbortSignal, notice: (message: string) => void,
) {
  const path = { run_id: runId };
  const pending = new Set<RunResource>();
  const dirty = new Set<RunResource>();
  return async (key: RunResource) => {
    if (pending.has(key)) {
      dirty.add(key);
      return;
    }
    pending.add(key);
    do {
      try {
        if (key === "run") {
          // An inventory read may already be in progress. Join the trailing read if it predates the event.
          const version = number(projection.snapshot().run.version);
          let run = record(await api.read("getRun", { path }, true));
          if (!signal.aborted && !dirty.has(key) && number(run.version) < version)
            run = record(await api.readFresh("getRun", { path }));
          if (!signal.aborted) projection.replaceRun(run);
        } else {
          const options = key === "approvals" ? { query: path, signal } : { path, signal };
          const rows = await api.list(collections[key], options);
          if (!signal.aborted) projection.replaceCollection(key, rows);
        }
      } catch (error) {
        if (!signal.aborted && !dirty.has(key)) notice(error instanceof Error ? error.message : String(error));
      }
    } while (!signal.aborted && dirty.delete(key));
    pending.delete(key);
  };
}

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
    let controller: AbortController | undefined;
    const restore = async () => {
      if (recovering || disposed) return;
      recovering = true;
      controller?.abort();
      controller = new AbortController();
      const { signal } = controller;
      unsubscribe();
      setStreamState("recovering");
      try {
        const snapshot = await loadRunSnapshot(api, runId, signal);
        if (signal.aborted) return;
        projection.restore(snapshot);
        api.refresh("listAgentTasks");
        const refresh = streamRefresh(api, runId, projection, signal, notice);
        unsubscribe = subscribe(
          { run_id: runId, after: text(snapshot.snapshot_cursor) },
          (event) => {
            if (signal.aborted) return;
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
              void refresh("run");
            }
            if (type === "message.completed" || type === "message.failed") {
              const id = text(event.event.payload.message_id);
              if (id)
                void request("getMessage", { path: { message_id: id }, signal })
                  .then((response) => {
                    if (!signal.aborted)
                      projection.replaceMessage(record(response.data));
                  })
                  .catch((error) => { if (!signal.aborted) notice(error.message); });
            }
            if (type.startsWith("approval."))
              void refresh("approvals");
            if (type.startsWith("input.")) {
              void refresh("questions");
              void refresh("inputs");
            }
            if (
              type.startsWith("subagent.") ||
              type === "run.finished" ||
              type === "recovery.required" ||
              restartedInvocation ||
              (type === "run.status" &&
                (event.event.payload.status !== "running" || resumed))
            )
              void refresh("invocations");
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
      controller?.abort();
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
