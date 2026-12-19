import { useEffect, useRef } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { text } from "../../../../../packages/client-core/records";
import { DialogTitle, IconButton } from "../../../../../packages/design-system/ui";
import { useModalFocus } from "../shared/use-modal-focus";
import { RunMetrics } from "./RunMetrics";

export function UsageDialog({ sessionId }: { sessionId: string }) {
  const { closeDialog, endpoint, selectedSessionId } = useClient();
  const t = useTranslation();
  const origin = useRef(endpoint);
  const panel = useRef<HTMLElement>(null);
  const visible =
    origin.current === endpoint && selectedSessionId === sessionId;
  useModalFocus(panel, closeDialog, visible);
  useEffect(() => {
    if (!visible) closeDialog();
  }, [visible, closeDialog]);
  const context = useQuery(
    "getSessionContextWindow",
    { path: { session_id: sessionId } },
    visible,
  );
  const row = context.row;
  const runId = text(row.run_id);
  const amount = (v: unknown) =>
    typeof v === "number" ? v.toLocaleString() : "—";
  if (!visible) return null;
  return (
    <div
      className="modal-backdrop"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) closeDialog();
      }}
    >
      <section
        className="modal usage-dialog"
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={t("Context and usage")}
      >
        <header>
          <DialogTitle icon="database">{t("Context and usage")}</DialogTitle>
          <IconButton icon="close" label="Close dialog" onClick={closeDialog} />
        </header>
        <div className="modal-body">
          {!context.loaded && !context.error ? (
            <p role="status">{t("Loading usage…")}</p>
          ) : context.error || row.session_id !== sessionId ? (
            <div className="usage-heading" role="status">
              <span>{t("Unable to load the session window.")}</span>
              <IconButton
                icon="refresh"
                label="Refresh usage"
                onClick={() => void context.reload().catch(() => {})}
              />
            </div>
          ) : (
            <>
              {runId && (
                <RunMetrics
                  runId={runId}
                  version={Number(row.context_version)}
                />
              )}
              <section className="usage-window">
                <div className="usage-heading">
                  <h4>{t("Session context window")}</h4>
                  <strong>
                    {amount(row.estimated_input_tokens)} /{" "}
                    {amount(row.input_capacity_tokens)}
                  </strong>
                </div>
                <p className="muted small">
                  {t("Remaining input space")} · {amount(row.remaining_tokens)}{" "}
                  {t("tokens")}
                </p>
              </section>
            </>
          )}
        </div>
      </section>
    </div>
  );
}
