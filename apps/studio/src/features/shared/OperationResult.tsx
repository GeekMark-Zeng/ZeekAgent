import { useEffect, useState } from "react";
import type { OperationId } from "../../../../../packages/client-sdk/generated/operation-types";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button } from "../../../../../packages/design-system/ui";
import { DataView } from "./DataView";
import { JobMonitor } from "./JobMonitor";
import { AuthorizationMonitor } from "./AuthorizationMonitor";
import { ApprovalById } from "./ResourceDecisions";
import { previewAction, previewBlocked } from "./result-actions";
import { Localized } from "../../../../../packages/design-system/i18n";
export function OperationResult({
  operation,
  value,
  path,
  input,
}: {
  operation: OperationId;
  value: unknown;
  path: Record<string, string>;
  input?: unknown;
}) {
  const row = record(value);
  if (operation === "executeCommand") {
    const source = record(input),
      data = record(row.data),
      sessionPath = { session_id: text(source.session_id) };
    if (row.kind === "preview" && source.name === "fork")
      return (
        <OperationResult
          operation="previewFork"
          value={data}
          path={sessionPath}
        />
      );
    if (row.kind === "job")
      return <JobMonitor id={text(data.job_id) || text(data.id)} />;
    return <DataView value={row.data ?? value} />;
  }
  if (
    ["planSkillImport", "planPluginImport", "getInstallationPlan"].includes(
      operation,
    ) &&
    row.id
  )
    return <InstallationReview id={text(row.id)} />;
  if (
    ["createMcpAuthorization", "getAuthorization"].includes(operation) &&
    row.id
  )
    return <AuthorizationMonitor id={text(row.id)} />;
  return (
    <>
      <PreviewReview
        operation={operation}
        value={row}
        path={path}
        input={record(input)}
      />
      {row.job_id ? (
        <JobMonitor id={text(row.job_id)} />
      ) : ["getJob", "getSessionTitleJob"].includes(operation) && row.id ? (
        <JobMonitor id={text(row.id)} />
      ) : (
        <DataView value={value} />
      )}
    </>
  );
}
function InstallationReview({ id }: { id: string }) {
  const query = useQuery("getInstallationPlan", { path: { plan_id: id } });
  return (
    <>
      {query.error && <p className="error-panel">{query.error.message}</p>}
      <PreviewReview
        operation="getInstallationPlan"
        value={query.row}
        path={{ plan_id: id }}
      />
      {(Array.isArray(query.row.approval_ids)
        ? query.row.approval_ids
        : []
      ).map((id) => (
        <ApprovalById key={String(id)} id={String(id)} />
      ))}
      {query.row.job_id ? (
        <JobMonitor id={text(query.row.job_id)} />
      ) : (
        <DataView value={query.data} />
      )}
    </>
  );
}
function PreviewReview({
  operation,
  value,
  path,
  input,
}: {
  operation: OperationId;
  value: RecordValue;
  path: Record<string, string>;
  input?: RecordValue;
}) {
  const { openAction, workspaceId } = useClient();
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!value.expires_at) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [value.expires_at]);
  const next = previewAction(operation, value, path, input);
  const blocked = previewBlocked(value, now);
  const converted = record(value.document || record(value.draft).document);
  return (
    <Localized>
      <div className="result-next-actions">
        {next && (
          <>
            <p>
              {blocked ||
                "Review the content below, then continue to confirmation."}
            </p>
            <Button
              primary
              disabled={!!blocked}
              onClick={() => openAction(next)}
            >
              Continue to confirmation
            </Button>
          </>
        )}
        {converted.schema_version === "zeek.workflow/1" && (
          <Button
            primary
            icon="graph"
            onClick={() =>
              openAction({
                operation: "createWorkflow",
                initial: {
                  name: text(
                    record(converted.display).name,
                    "Converted workflow",
                  ),
                  write_scope: workspaceId
                    ? { scope: "workspace", workspace_id: workspaceId }
                    : { scope: "user" },
                  document: converted,
                  enabled: false,
                },
              })
            }
          >
            Edit and save workflow
          </Button>
        )}
      </div>
    </Localized>
  );
}
