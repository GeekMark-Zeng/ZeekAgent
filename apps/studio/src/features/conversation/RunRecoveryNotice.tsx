import { useLayoutEffect, useRef } from "react";
import { modelRecoveryMessage } from "../../../../../packages/client-core/model-recovery";
import { Localized, useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { text, versionHeaders, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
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
  const panel = useRef<HTMLElement>(null);
  const returnFocus = useRef<OperationSource | undefined>(undefined);
  useLayoutEffect(() => {
    const target = returnFocus.current;
    if (!target || source || !panel.current) return;
    returnFocus.current = undefined;
    const rows = panel.current.querySelectorAll<HTMLButtonElement>(
      "button[data-operation-id]:enabled",
    );
    const original =
      target.databaseEpoch === page.row.database_epoch &&
      Array.from(rows).find((row) => row.dataset.operationId === target.id);
    (original || panel.current).focus();
  }, [source, page.row.database_epoch]);
  const available =
    page.loaded && !page.loading && !page.error && !!page.row.database_epoch;
  const reviewed =
    available && !page.previous && !page.row.next_cursor && !page.rows.length;
  const confirmed =
    !!run?.checkpoint_ref && run.checkpoint_sync === "confirmed";
  const runningEffect = page.row.has_running_operations === true;
  const pendingApproval =
    Array.isArray(run?.pending_approval_ids) &&
    run.pending_approval_ids.length > 0;
  let resumeHint = modelRecoveryMessage(run?.reason, true) || "Reconcile unknown effects before resuming this run.";
  if (reviewed) {
    if (runningEffect)
      resumeHint = "Waiting for the running operation to finish.";
    else if (pendingApproval)
      resumeHint = "Resolve pending approvals before resuming this run.";
    else
      resumeHint = confirmed
        ? "Resume from the confirmed checkpoint to continue this run."
        : "A confirmed checkpoint is required to resume this run.";
  }
  return (
    <Localized>
      <section
        ref={panel}
        tabIndex={-1}
        className={run ? "run-recovery-notice" : undefined}
        aria-label={run ? t("Recovery required") : undefined}
      >
        {run && (
          <header className="run-recovery-header">
            <Glyph name="warning" size={19} />
            <div role="alert">
              <strong>Recovery required</strong>
              <p>{t(resumeHint)}</p>
            </div>
            <Button
              icon="play"
              iconOnly={false}
              disabled={
                !reviewed || !confirmed || runningEffect || pendingApproval
              }
              onClick={() =>
                openAction({
                  operation: "resumeRun",
                  presentation: "confirmed-checkpoint",
                  lockVersion: true,
                  onSuccess: source
                    ? () => {
                        if (panel.current) selectSession(sessionId);
                      }
                    : undefined,
                  lockedFields: [
                    "expected_version",
                    "expected_generation",
                    "action",
                    "checkpoint_ref",
                  ],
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
            <button
              type="button"
              className="run-recovery-back"
              onClick={() => {
                if (run) returnFocus.current = source;
                selectSession(sessionId);
              }}
            >
              <Glyph name={run ? "back" : "close"} size={14} />
              {t(
                run ? "Back to pending operations" : "Close referenced result",
              )}
            </button>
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
