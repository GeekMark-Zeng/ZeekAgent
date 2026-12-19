import { useEffect } from "react";
import { ServiceError } from "../../../../packages/client-sdk/protocol";
import { useClient } from "./client-context";
import { useQuery, useQuerySnapshot } from "./queries";
import { number, text } from "../../../../packages/client-core/records";

export function useSessionTitleJob(sessionId: string, observe = false) {
  const { api, connected } = useClient();
  const options = { path: { session_id: sessionId } };
  const key = api.key("getSessionTitleJob", options);
  const state = useQuerySnapshot(api, key);
  const missing =
    state.error instanceof ServiceError && state.error.detail.status === 404;
  const job = useQuery(
    "getSessionTitleJob",
    options,
    observe && !!sessionId && !missing,
  );
  const status = text(job.row.status);
  const version = number(job.row.version);
  useEffect(() => {
    if (
      observe &&
      connected &&
      sessionId &&
      !missing &&
      api.snapshot(key).loaded
    )
      void api
        .read("getSessionTitleJob", { path: { session_id: sessionId } }, true)
        .catch(() => {});
  }, [api, observe, connected, sessionId]);
  useEffect(() => {
    if (
      !observe ||
      !connected ||
      !sessionId ||
      job.error ||
      !["queued", "running", "waiting_approval"].includes(status)
    )
      return;
    // Titles can complete after run.finished. Their lifetime is independent of the run view.
    const timer = setInterval(() => {
      void api
        .read("getSessionTitleJob", { path: { session_id: sessionId } }, true)
        .catch(() => {});
    }, 1500);
    return () => clearInterval(timer);
  }, [api, observe, connected, sessionId, status, job.error]);
  useEffect(() => {
    if (!observe || !connected || !sessionId || status !== "succeeded") return;
    // A skipped generated title may differ from a manual rename. Read Session instead of applying Job.result.title.
    void api
      .read("getSession", { path: { session_id: sessionId } }, true)
      .catch(() => {});
    api.refresh("listSessions");
  }, [api, observe, connected, sessionId, status, version]);
  return { ...job, missing };
}
