import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { request, subscribe } from "../bridge/channel-client";
import { useClient } from "./client-context";
import { RunProjection } from "./run-projection";
import { record, records, text } from "./records";
export function useRunStream(runId: string) {
  const { api, connected, notice } = useClient();
  const projection = useMemo(() => new RunProjection(), [runId]);
  const view = useSyncExternalStore(projection.subscribe, projection.snapshot);
  const [streamState, setStreamState] = useState("idle");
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
        const snapshot = record(
          (await request("getRunSnapshot", { path: { run_id: runId } })).data,
        );
        for (const [key, initialLink] of Object.entries(
          record(snapshot.page_links),
        )) {
          let link = text(initialLink);
          const rows = records(snapshot[key]);
          const seen = new Set<string>();
          while (link) {
            if (seen.has(link)) throw new Error("Repeated snapshot page link.");
            seen.add(link);
            const page = record((await api.follow(link)).data);
            rows.push(...records(page.items));
            const cursor = text(page.next_cursor);
            if (!cursor) {
              link = "";
              continue;
            }
            const next = new URL(link, "http://core.local");
            next.searchParams.set("cursor", cursor);
            link = next.pathname + next.search;
          }
          snapshot[key] = rows;
        }
        if (disposed) return;
        projection.restore(snapshot);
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
            if (
              event.type !== "stream_event" ||
              !projection.apply(event.event, event.cursor)
            )
              return;
            const type = event.event.type;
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
            if (type.startsWith("subagent."))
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
    };
  }, [api, runId, projection, connected]);
  return { ...view, streamState };
}
