import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { CoordinatorReply } from "./CoordinationTranscript";
import { briefWorkspaceSummary, WorkspaceSessionLinks } from "./WorkspaceSummary";

export function useLatestWorkspaceProgress(goal: string, epoch: string, eligible: boolean) {
  const prefs = useQuery("getHyperNotificationPreferences", {}, eligible);
  const enabled = eligible && !prefs.error &&
    prefs.row.database_epoch === epoch &&
    prefs.row.progress_in_conversation === true;
  const summary = useQuery(
    "getHyperLatestProgressReport",
    { path: { objective_id: goal } },
    enabled,
  );
  const source = record(summary.row.report);
  return {
    source: enabled && !summary.error && summary.row.objective_id === goal && source.id && source.excerpt
      ? source : undefined,
    settled: !eligible || (prefs.loaded && !prefs.error && prefs.row.database_epoch === epoch &&
      (!enabled || summary.loaded && !summary.error && summary.row.objective_id === goal)),
  };
}

export function LatestWorkspaceProgress({ source }: { source: RecordValue }) {
  const t = useTranslation();
  return (
    <CoordinatorReply id={`progress-${text(source.id)}`} sentAt={text(source.created_at)}>
      <div className="markdown-body hyper-reply-excerpt">
        <p><strong>{t("Latest workspace progress")}</strong>{" · "}
          <span data-no-i18n>{text(source.workspace_name)}</span></p>
        <p data-no-i18n>{briefWorkspaceSummary(source.excerpt || source.summary)}</p>
      </div>
      <WorkspaceSessionLinks sources={[source]} />
    </CoordinatorReply>
  );
}
