import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";

export function ApprovalContinuation({
  approvals,
  generation,
}: {
  approvals: RecordValue[];
  generation: number;
}) {
  const latest = approvals.reduce<RecordValue | undefined>((previous, item) => {
    if (item.generation !== generation || !item.continuation_job_id)
      return previous;
    return !previous || text(item.updated_at) > text(previous.updated_at)
      ? item
      : previous;
  }, undefined);
  return latest ? (
    <ContinuationStatus
      key={text(latest.continuation_job_id)}
      approval={latest}
    />
  ) : null;
}

function ContinuationStatus({ approval }: { approval: RecordValue }) {
  const t = useTranslation();
  const job = useQuery("getJob", {
    path: { job_id: text(approval.continuation_job_id) },
  });
  const result = record(job.row.result);
  const owned =
    job.row.id === approval.continuation_job_id &&
    job.row.run_id === approval.run_id &&
    job.row.kind === "approval_continuation";
  const admitted =
    owned &&
    job.row.status === "succeeded" &&
    result.kind === job.row.kind &&
    !!text(result.checkpoint_id) &&
    result.approval_id === approval.id &&
    result.approval_version === approval.version &&
    result.run_id === approval.run_id &&
    result.generation === approval.generation;
  const pending =
    owned && (job.row.status === "queued" || job.row.status === "running");
  const label =
    approval.status === "approved"
      ? "Approval recorded"
      : approval.status === "rejected"
        ? "Rejection recorded"
        : "Edit recorded";
  const status = admitted
    ? "Continuation admitted"
    : pending
      ? "Waiting for checkpoint verification"
      : owned && job.row.status === "cancelled"
        ? "Continuation cancelled"
        : job.loaded
          ? "Continuation needs review"
          : "Reading continuation status…";
  return (
    <Localized>
      <div className="approval-continuation" role="status">
        <Glyph name={admitted ? "check" : "history"} size={15} />
        <div>
          <strong>{t(label)}</strong>
          <span>
            {job.error ? t("Continuation status unavailable") : t(status)}
          </span>
          {owned &&
            records(job.row.diagnostics).map((entry) => (
              <small key={text(entry.code)} data-no-i18n>
                {text(entry.message)}
              </small>
            ))}
          {job.error && (
            <button
              className="text-button"
              onClick={() => void job.reload().catch(() => {})}
            >
              Retry
            </button>
          )}
        </div>
      </div>
    </Localized>
  );
}
