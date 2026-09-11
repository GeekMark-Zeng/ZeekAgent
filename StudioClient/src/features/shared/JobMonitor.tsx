import { useEffect } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text, record, type RecordValue } from "../../state/records";
import { Badge, Glyph } from "../../ui";
import { DataView } from "./DataView";
import { Localized } from "../../i18n";
export function JobMonitor({
  id,
  onComplete,
}: {
  id: string;
  onComplete?: (result: RecordValue) => void;
}) {
  const { api } = useClient();
  const job = useQuery("getJob", { path: { job_id: id } }, !!id);
  const status = text(job.row.status);
  useEffect(() => {
    if (
      !id ||
      ["succeeded", "failed", "cancelled", "recovery_required"].includes(status)
    )
      return;
    const timer = setInterval(() => {
      void api.read("getJob", { path: { job_id: id } }, true).catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [api, id, status]);
  useEffect(() => {
    if (status === "succeeded") onComplete?.(record(job.row.result));
  }, [id, status]);
  return (
    <Localized>
      <div className="job-monitor" role="status">
        <div className="schema-heading">
          <strong>
            <Glyph name="activity" size={15} />{" "}
            {text(job.row.kind, "Background job")}
          </strong>
          <Badge>{status || "Loading…"}</Badge>
        </div>
        {job.error && <p className="error-panel">{job.error.message}</p>}
        {job.row.result !== undefined && job.row.result !== null && (
          <DataView value={job.row.result} />
        )}
        <details>
          <summary>Job details</summary>
          <DataView value={job.data} />
        </details>
      </div>
    </Localized>
  );
}
