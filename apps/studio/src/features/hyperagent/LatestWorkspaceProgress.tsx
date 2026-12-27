import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { CoordinatorReply } from "./CoordinationTranscript";
import { WorkspaceSessionLinks } from "./WorkspaceSummary";
import { WorkspaceReplyContent, workspaceReplyProse } from "./WorkspaceReplyContent";

export function useLatestWorkspaceProgress(goal: string, epoch: string, live: boolean, stages: boolean) {
  const prefs = useQuery("getHyperNotificationPreferences", {}, live || stages);
  const visible = !prefs.error &&
    prefs.row.database_epoch === epoch &&
    prefs.row.progress_in_conversation === true;
  const enabled = live && visible;
  const summary = useQuery(
    "getHyperLatestProgressReport",
    { path: { objective_id: goal } },
    enabled,
  );
  const source = record(summary.row.report);
  return {
    // The newest workspace report can also be a decision, result or delivery.
    // Those belong to their durable notices, never to the progress preview.
    source: enabled && !summary.error && summary.row.objective_id === goal && source.id &&
      source.kind === "progress" && workspaceReplyProse(source.excerpt)
      ? source : undefined,
    visible,
    loading: prefs.loading && !prefs.error,
  };
}

export function LatestWorkspaceProgress({ source }: { source: RecordValue }) {
  return (
    <CoordinatorReply id={`progress-${text(source.id)}`} sentAt={text(source.created_at)}>
      <WorkspaceReplyContent source={source} fallback={text(source.excerpt || source.summary)} brief />
      <WorkspaceSessionLinks sources={[source]} />
    </CoordinatorReply>
  );
}
