import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { useQuery } from "../../state/queries";
import { record, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { OriginalReport } from "./WorkspaceReports";

function ProgressReportDialog({
  goal,
  title,
  source,
  close,
}: {
  goal: string;
  title: string;
  source: RecordValue;
  close: () => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const t = useTranslation();
  useModalFocus(panel, close);
  return createPortal(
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
          <OriginalReport goal={goal} goalTitle={title} source={source} />
        </div>
      </section>
    </div>,
    document.querySelector(".app") ?? document.body,
  );
}

export function LatestWorkspaceProgress({
  goal,
  title,
  epoch,
}: {
  goal: string;
  title: string;
  epoch: string;
}) {
  const prefs = useQuery("getHyperNotificationPreferences");
  const enabled =
    !prefs.error &&
    prefs.row.database_epoch === epoch &&
    prefs.row.progress_in_conversation === true;
  const summary = useQuery(
    "getHyperLatestProgressReport",
    { path: { objective_id: goal } },
    enabled,
  );
  const [opened, setOpened] = useState<RecordValue>();
  const { preferences } = usePreferences();
  const t = useTranslation();
  const source = record(summary.row.report);
  const date = text(source.created_at);
  return (
    <>
      {enabled &&
        (summary.error ? (
          <div className="hyper-latest-error" role="alert">
            {summary.error.message}{" "}
            <Button
              icon="refresh"
              onClick={() => void summary.reload().catch(() => {})}
            >
              Retry
            </Button>
          </div>
        ) : (
          summary.row.objective_id === goal &&
          !!source.id && (
            <button
              type="button"
              className="hyper-latest-progress"
              aria-haspopup="dialog"
              onClick={() => setOpened(source)}
            >
              <Glyph name="activity" size={15} />
              <span className="hyper-progress-copy">
                <span className="hyper-progress-origin">
                  <strong>{t("Latest workspace progress")}</strong>
                  <span data-no-i18n>{text(source.workspace_name)}</span>
                  {date && (
                    <time dateTime={date}>
                      {new Date(date).toLocaleTimeString(preferences.language, {
                        hour: "2-digit",
                        minute: "2-digit",
                        hourCycle: "h23",
                      })}
                    </time>
                  )}
                </span>
                <span className="hyper-progress-excerpt" data-no-i18n>
                  {text(source.excerpt)}
                </span>
              </span>
              <Glyph name="right" size={14} />
            </button>
          )
        ))}
      {opened && (
        <ProgressReportDialog
          goal={goal}
          title={title}
          source={opened}
          close={() => setOpened(undefined)}
        />
      )}
    </>
  );
}
