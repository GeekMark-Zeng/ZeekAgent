import { useEffect } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  text,
  record,
  records,
  versionHeaders,
  type RecordValue,
} from "../../state/records";
import { Badge, Button, Glyph } from "../../ui";
import { DataView } from "./DataView";
import { ApprovalById, OperationResolution } from "./ResourceDecisions";
import { Localized } from "../../i18n";
import { SessionCleanupResult } from "../workspaces/SessionCleanupResult";
export function JobMonitor({
  id,
  onComplete,
}: {
  id: string;
  onComplete?: (result: RecordValue) => void;
}) {
  const { api, openAction, workspaceId, connected } = useClient();
  const job = useQuery("getJob", { path: { job_id: id } }, !!id);
  const status = text(job.row.status);
  const cleanup = job.row.kind === "session_delete";
  const operations = useQuery(
    "listJobOperations",
    { path: { job_id: id } },
    !!id && ["failed", "recovery_required"].includes(status),
  );
  const unknown = operations.rows.filter(
    (operation) => operation.status === "unknown",
  );
  const blocked = operations.rows.some(
    (operation) =>
      !["succeeded", "not_started"].includes(text(operation.status)),
  );
  const result = record(job.row.result),
    draft = record(record(result.draft).document);
  useEffect(() => {
    if (
      !id ||
      !connected ||
      ["succeeded", "failed", "cancelled", "recovery_required"].includes(status)
    )
      return;
    const timer = setInterval(() => {
      void api.read("getJob", { path: { job_id: id } }, true).catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [api, id, status, connected]);
  useEffect(() => {
    if (status === "succeeded") onComplete?.(result);
  }, [id, status]);
  useEffect(() => {
    if (["working_copy", "fork"].includes(text(job.row.kind)) && status)
      api.refresh("getWorkingCopy");
  }, [api, id, status, job.row.kind]);
  return (
    <Localized>
      <div className="job-monitor" role="status">
        <div className="schema-heading">
          <strong>
            <Glyph name="activity" size={15} />
            {job.row.kind === "session_delete"
              ? "Session cleanup"
              : text(job.row.kind, "Background job")}
          </strong>
          <Badge>{status || "Loading…"}</Badge>
        </div>
        {job.error && <p className="error-panel">{job.error.message}</p>}
        {cleanup && ["failed", "recovery_required"].includes(status) && (
          <p className="muted small">
            Cleanup failed. The session stays in Session cleanup so you can
            inspect and continue it.
          </p>
        )}
        {records(job.row.diagnostics).map((diagnostic, index) => (
          <p className="error-panel" key={`${diagnostic.code}:${index}`}>
            {text(diagnostic.message)}
          </p>
        ))}
        {(Array.isArray(job.row.approval_ids) ? job.row.approval_ids : []).map(
          (id) => (
            <ApprovalById key={String(id)} id={String(id)} />
          ),
        )}
        {unknown.map((operation) => (
          <OperationResolution key={text(operation.id)} operation={operation} />
        ))}
        {["failed", "recovery_required"].includes(status) && (
          <Button
            icon="play"
            iconOnly={cleanup ? false : undefined}
            disabled={!operations.loaded || !!operations.error || blocked}
            onClick={() =>
              openAction({
                operation: "resumeJob",
                options: {
                  path: { job_id: id },
                  headers: versionHeaders(job.row),
                },
                initial: { expected_version: job.row.version },
                lockedFields: ["expected_version"],
                lockVersion: true,
              })
            }
          >
            {cleanup ? "Continue cleanup" : "Resume job"}
          </Button>
        )}
        {job.row.kind === "index_rebuild" &&
          ["queued", "running", "waiting_approval"].includes(status) && (
            <Button
              icon="stop"
              onClick={() =>
                openAction({
                  operation: "cancelMemoryIndexJob",
                  options: {
                    path: { job_id: id },
                    headers: versionHeaders(job.row),
                  },
                  initial: { expected_version: job.row.version },
                })
              }
            >
              Cancel indexing
            </Button>
          )}
        {job.row.result !== undefined &&
          job.row.result !== null &&
          (job.row.kind === "session_delete" && status === "succeeded" ? (
            <SessionCleanupResult result={result} />
          ) : (
            <DataView value={job.row.result} />
          ))}
        {draft.schema_version === "zeek.workflow/1" && (
          <Button
            primary
            icon="graph"
            onClick={() =>
              openAction({
                operation: "createWorkflow",
                initial: {
                  name: text(record(draft.display).name, "Converted workflow"),
                  write_scope: workspaceId
                    ? { scope: "workspace", workspace_id: workspaceId }
                    : { scope: "user" },
                  document: draft,
                  enabled: false,
                },
              })
            }
          >
            Edit and save workflow
          </Button>
        )}
        {Array.isArray(job.row.artifact_ids) &&
          job.row.artifact_ids.length > 0 && (
            <DataView value={{ artifact_ids: job.row.artifact_ids }} />
          )}
        <details>
          <summary>Job details</summary>
          <DataView value={job.data} />
        </details>
      </div>
    </Localized>
  );
}
