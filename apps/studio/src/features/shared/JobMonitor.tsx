import { useEffect } from "react";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import {
  text,
  record,
  records,
  versionHeaders,
  type RecordValue,
} from "../../../../../packages/client-core/records";
import { Badge, Button, Glyph } from "../../../../../packages/design-system/ui";
import { jobLabel } from "../../../../../packages/client-core/shared/job-label";
import { DataView } from "./DataView";
import { ApprovalById, OperationResolution } from "./ResourceDecisions";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useJobStatus } from "./use-job-status";
export function JobMonitor({
  id,
  onComplete,
  compact = false,
}: {
  id: string;
  onComplete?: (result: RecordValue) => void;
  compact?: boolean;
}) {
  const { api, openAction, workspaceId } = useClient();
  const t = useTranslation();
  const { job, status, internal } = useJobStatus(id);
  const operations = useQuery(
    "listJobOperations",
    { path: { job_id: id } },
    !!id && !internal && ["failed", "recovery_required"].includes(status),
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
  const probe = job.row.kind === "provider_test";
  const outcome =
    probe && status === "succeeded" && typeof result.valid === "boolean"
      ? result.valid
      : undefined;
  useEffect(() => {
    if (status === "succeeded") onComplete?.(result);
  }, [id, status]);
  useEffect(() => {
    if (["working_copy", "fork"].includes(text(job.row.kind)) && status)
      api.refresh("getWorkingCopy");
  }, [api, id, status, job.row.kind]);
  if (internal) return null;
  return (
    <Localized>
      <div className="job-monitor" role="status">
        <div className="schema-heading">
          <strong>
            <Glyph name="activity" size={15} />
            {jobLabel(job.row.kind)}
          </strong>
          {outcome === undefined ? (
            <Badge>{status || "Loading…"}</Badge>
          ) : (
            <Badge tone={outcome ? "green" : "amber"}>
              {outcome ? "Available" : "Unavailable"}
            </Badge>
          )}
        </div>
        {outcome === false &&
          records(result.diagnostics).map((item, index) => {
            const seconds = record(item.details).timeout_seconds;
            const message =
              item.code === "provider_test_timeout" &&
              typeof seconds === "number"
                ? t("Test timed out after {seconds} seconds.").replace(
                    "{seconds}",
                    String(seconds),
                  )
                : text(item.message);
            return (
              <p className="error-panel" key={index}>
                {message}
              </p>
            );
          })}
        {job.error && <p className="error-panel">{job.error.message}</p>}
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
            Resume job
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
        {!compact &&
          !probe &&
          job.row.result !== undefined &&
          job.row.result !== null && <DataView value={job.row.result} />}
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
        {!compact && (
          <details>
            <summary>Job details</summary>
            <DataView value={job.data} />
          </details>
        )}
      </div>
    </Localized>
  );
}
