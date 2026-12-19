import { useEffect } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";

export function useJobStatus(id: string) {
  const { api, connected } = useClient();
  const job = useQuery("getJob", { path: { job_id: id } }, !!id);
  const status = text(job.row.status);
  const internal = job.row.kind === "session_delete";
  const settled = ["succeeded", "failed", "cancelled", "recovery_required"].includes(status);
  useEffect(() => {
    if (!id || internal || !connected || settled) return;
    const timer = setInterval(() => {
      void api.read("getJob", { path: { job_id: id } }, true).catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [api, id, settled, connected, internal]);
  return { job, status, internal, settled };
}
