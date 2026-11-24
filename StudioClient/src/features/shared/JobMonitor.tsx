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
import { Localized, useTranslation } from "../../i18n";
export function JobMonitor({
  id,
  onComplete,
  onOpenSdkSettings,
  compact = false,
}: {
  id: string;
  onComplete?: (result: RecordValue) => void;
  onOpenSdkSettings?: () => void;
  compact?: boolean;
}) {
  const { api, openAction, workspaceId, connected } = useClient();
  const t = useTranslation();
  const job = useQuery("getJob", { path: { job_id: id } }, !!id);
  const status = text(job.row.status);
  const internal = job.row.kind === "session_delete";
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
    if (
      !id ||
      internal ||
      !connected ||
      ["succeeded", "failed", "cancelled", "recovery_required"].includes(status)
    )
      return;
    const timer = setInterval(() => {
      void api.read("getJob", { path: { job_id: id } }, true).catch(() => {});
    }, 1200);
    return () => clearInterval(timer);
  }, [api, id, status, connected, internal]);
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
            {probe
              ? "Model test"
              : job.row.kind === "model_discovery"
                ? "Model discovery"
                : text(job.row.kind, "Background job")}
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
        {outcome === false && onOpenSdkSettings && records(result.diagnostics).some(
          (item) => item.code === "dependency_unavailable" && (
            record(item.details).reason === "sdk_runtime_not_installed" ||
            item.message === "Install the locked SDK runtime before use."
          ),
        ) && (
          <Button icon="settings" onClick={onOpenSdkSettings}>Open SDK settings</Button>
        )}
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
