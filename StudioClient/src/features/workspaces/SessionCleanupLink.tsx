import { useEffect } from "react";
import { Localized } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../state/records";
import { Badge, Button } from "../../ui";

export function SessionCleanupLink({
  sessionId,
  jobId,
}: {
  sessionId: string;
  jobId: string;
}) {
  const { api, connected, openAction } = useClient();
  const job = useQuery("getJob", { path: { job_id: jobId } });
  useEffect(() => {
    if (connected)
      void api
        .read("getJob", { path: { job_id: jobId } }, true)
        .catch(() => {});
  }, [api, connected, jobId]);
  const status = text(job.row.status);
  const label = ["failed", "recovery_required"].includes(status)
    ? "Cleanup failed"
    : status === "succeeded"
      ? "Cleanup complete"
      : status === "cancelled"
        ? "Cleanup stopped"
        : status
          ? "Cleanup in progress"
          : "Cleanup status unavailable";
  return (
    <Localized>
      <div className="session-cleanup-link">
        <Badge>{label}</Badge>
        <Button
          icon="activity"
          iconOnly={false}
          onClick={() =>
            openAction({
              operation: "deleteSession",
              options: { path: { session_id: sessionId } },
            })
          }
        >
          View cleanup
        </Button>
      </div>
    </Localized>
  );
}
