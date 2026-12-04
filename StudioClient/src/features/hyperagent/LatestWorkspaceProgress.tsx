import { useRef } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../state/records";
import { Glyph, IconButton } from "../../ui";
import { useDialogPortal } from "../shared/overlay-suspension";
import { CoordinatorReply } from "./CoordinationTranscript";
import { OriginalReport } from "./WorkspaceReports";

export function ProgressReportDialog({
  goal,
  title,
  source,
  close,
  showReview,
}: {
  goal: string;
  title: string;
  source: RecordValue;
  close: () => void;
  showReview?: boolean;
}) {
  const panel = useRef<HTMLElement>(null);
  const t = useTranslation();
  const portal = useDialogPortal(panel, close);
  return portal(
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) close();
      }}
    >
      <section
        ref={panel}
        className="modal hyper-progress-dialog"
        role="dialog"
        aria-modal="true"
        aria-label={t("Progress report")}
      >
        <header>
          <h2>{t("Progress report")}</h2>
          <IconButton icon="close" label="Close" onClick={close} />
        </header>
        <div className="modal-body">
          <OriginalReport goal={goal} goalTitle={title} source={source} showReview={showReview} />
        </div>
      </section>
    </div>,
  );
}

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
  return enabled && !summary.error && summary.row.objective_id === goal && source.id && source.excerpt
    ? source : undefined;
}

export function LatestWorkspaceProgress({ source, openReport }: {
  source: RecordValue; openReport: (source: RecordValue) => void;
}) {
  const t = useTranslation();
  return (
    <CoordinatorReply id={`progress-${text(source.id)}`} instant={text(source.created_at)}>
      <div className="markdown-body hyper-reply-excerpt">
        <p><strong>{t("Latest workspace progress")}</strong>{" · "}
          <span data-no-i18n>{text(source.workspace_name)}</span></p>
        <p data-no-i18n>{text(source.excerpt)}</p>
      </div>
      <button type="button" className="text-button hyper-reply-link" aria-haspopup="dialog"
        onClick={() => openReport(source)}>
        {t("Open workspace report")} <Glyph name="right" size={13} />
      </button>
    </CoordinatorReply>
  );
}
