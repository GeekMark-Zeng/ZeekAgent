import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { text, versionHeaders, type RecordValue } from "../../state/records";
import { Button, Glyph } from "../../ui";
import {
  PendingOperationLinks,
  RecoveryOperationDetail,
  type OperationSource,
  useRecoveryPage,
} from "../shared/OperationRecovery";

export function RunRecoveryNotice({
  sessionId,
  run,
  source,
}: {
  sessionId: string;
  run?: RecordValue;
  source?: OperationSource;
}) {
  const t = useTranslation();
  const { openAction, selectSession } = useClient();
  const runId = text(run?.id);
  const page = useRecoveryPage(sessionId, runId);
  const available =
    page.loaded && !page.loading && !page.error && !!page.row.database_epoch;
  return (
    <Localized>
      <section
        className={run ? "run-recovery-notice" : undefined}
        aria-label={run ? t("Recovery required") : undefined}
      >
        {run && (
          <header className="run-recovery-header">
            <Glyph name="warning" size={19} />
            <div role="alert">
              <strong>Recovery required</strong>
              <p>Reconcile unknown effects before resuming this run.</p>
            </div>
            <Button
              icon="play"
              iconOnly={false}
              disabled={
                !available ||
                !!page.previous ||
                !!page.row.next_cursor ||
                !!page.rows.length ||
                !run.checkpoint_ref ||
                run.checkpoint_sync !== "confirmed"
              }
              onClick={() =>
                openAction({
                  operation: "resumeRun",
                  options: {
                    path: { run_id: runId },
                    headers: versionHeaders(run),
                  },
                  initial: {
                    expected_version: run.version,
                    expected_generation: run.generation,
                    action: "continue",
                    checkpoint_ref: run.checkpoint_ref,
                  },
                })
              }
            >
              Resume run
            </Button>
          </header>
        )}
        {source ? (
          <>
            <RecoveryOperationDetail
              key={JSON.stringify(source)}
              sessionId={sessionId}
              source={source}
            />
            {run && (
              <button
                type="button"
                className="run-recovery-back"
                onClick={() => selectSession(sessionId)}
              >
                <Glyph name="back" size={14} />
                {t("Back to pending operations")}
              </button>
            )}
          </>
        ) : (
          <PendingOperationLinks
            page={page}
            runId={runId}
            onOpen={(next) => selectSession(sessionId, next)}
          />
        )}
      </section>
    </Localized>
  );
}
