import { useSyncExternalStore } from "react";
import { useClient } from "../../state/client-context";
import { DataView } from "../shared/DataView";
import { useSessionTitleJob } from "../../state/use-session-title-job";
import { record, records, text } from "../../state/records";
import { Badge, Button, IconButton } from "../../ui";

export function SessionTitleUsage({ sessionId }: { sessionId: string }) {
  const { api, openAction, notice } = useClient();
  const started = useSyncExternalStore(api.subscribe, () =>
    api.sessionStart(sessionId),
  );
  const job = useSessionTitleJob(sessionId);
  const result = record(job.row.result);
  const id = text(job.row.id) || text(started?.title_job_id);
  const legacy =
    !!started && !started.title_job_id && Object.hasOwn(started, "title_usage");
  const usage = result.usage ?? (legacy ? started.title_usage : undefined);
  if (!id && !legacy && (!job.error || job.missing)) return null;
  const failed = ["failed", "recovery_required", "cancelled"].includes(
    text(job.row.status),
  );
  return (
    <details className="context-raw-diagnostics">
      <summary>
        Title generation usage{" "}
        {id && <Badge>{text(job.row.status) || "Loading…"}</Badge>}
      </summary>
      <p className="muted small">
        Separate from run usage. Unreported values remain unknown.
      </p>
      {id &&
        ["queued", "running", "waiting_approval"].includes(
          text(job.row.status),
        ) && (
          <p className="muted small">
            The title updates in the background after the first reply or when
            the run waits for you.
          </p>
        )}
      {failed && (
        <p className="error-panel">
          Title generation failed. Your conversation is unaffected.
        </p>
      )}
      {records(job.row.diagnostics).map((diagnostic, index) => (
        <p data-no-i18n key={index}>
          {text(diagnostic.message)}
        </p>
      ))}
      {result.applied === false && (
        <p className="muted small">Your manually edited title was kept.</p>
      )}
      {usage !== undefined && <DataView value={usage} />}
      {job.error && !job.missing && (
        <p className="error-panel" data-no-i18n>
          {job.error.message}
        </p>
      )}
      <div className="actions">
        {id && (
          <Button
            icon="activity"
            onClick={() =>
              openAction({
                operation: "getJob",
                options: { path: { job_id: id } },
              })
            }
          >
            View title job
          </Button>
        )}
        {job.error && !job.missing && (
          <IconButton
            icon="refresh"
            label="Refresh title job"
            onClick={() =>
              void api
                .read(
                  "getSessionTitleJob",
                  { path: { session_id: sessionId } },
                  true,
                )
                .catch((error) => notice(error.message))
            }
          />
        )}
      </div>
    </details>
  );
}
