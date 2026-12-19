import { useEffect, useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient, type ConversationSource } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { records, text } from "../../../../../packages/client-core/records";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { ArtifactPreview } from "../conversation/ArtifactPreview";
import { usePanelVisible } from "../docking/panel-visibility";
import { MenuSelect } from "../shared/MenuSelect";
import { useVerificationBrowserState } from "./use-verification-browser-state";

export function RecordedScreenshots({ sessionId, report }: {
  sessionId: string;
  report: Extract<ConversationSource, { kind: "browser_report" }>;
}) {
  const { api, selectSession } = useClient();
  const t = useTranslation();
  const visible = usePanelVisible();
  const [selected, setSelected] = useState("");
  const [actualSize, setActualSize] = useState(false);
  const browser = useVerificationBrowserState(sessionId);
  const options = {
    path: { process_id: report.id },
    query: { session_id: sessionId, run_id: report.runId, generation: report.generation, report_id: report.reportId },
  };
  const page = useQuery("listProcessBrowserScreenshots", options, visible);
  const key = api.key("listProcessBrowserScreenshots", options);
  useEffect(() => () => api.evict("listProcessBrowserScreenshots", options), [api, key]);
  const captures = records(page.row.items);
  const capture = captures.find(item => item.artifact_id === selected) ?? captures[0];
  const canFollow = browser?.executions.some(item => item.session_id === sessionId) ||
    browser?.screenshots?.some(item => item.session_id === sessionId && item.artifact_id !== capture?.artifact_id);
  const step = (value: unknown) => t("Step {step}").replace("{step}", String(value));
  return (
    <section className="browser-panel" aria-label={t("Verification preview")}>
      <header className="browser-report-toolbar">
        {captures.length > 1 ? (
          <MenuSelect icon="image" label="Recorded screenshots" value={text(capture.artifact_id)}
            options={captures.map(item => ({
              value: text(item.artifact_id), label: text(item.filename), description: step(item.step),
            }))} onChange={setSelected} />
        ) : <span><Glyph name="image" size={15} />{capture ? step(capture.step) : t("Recorded screenshots")}</span>}
        <div className="browser-report-actions">
          {capture && <button type="button" className="browser-size-toggle" aria-pressed={actualSize}
            aria-label={t("Actual size")} title={t(actualSize ? "Fit screenshot to panel" : "Actual size")}
            onClick={() => setActualSize(value => !value)}>
            <span data-no-i18n>1:1</span>
          </button>}
          {canFollow && <button type="button" className="text-button" onClick={() => selectSession(sessionId)}>
            {t("Follow latest preview")}
          </button>}
        </div>
      </header>
      <div className="browser-panel-surface">
        {page.error ? <div className="browser-panel-empty" role="alert">
          <p>{t(page.error.message)}</p><Button onClick={() => void page.reload().catch(() => {})}>{t("Retry")}</Button>
        </div> : !page.loaded ? <div className="browser-panel-empty" role="status">{t("Loading…")}</div>
        : capture ? visible && (
          <ArtifactPreview key={text(capture.artifact_id)} id={text(capture.artifact_id)} image actualSize={actualSize}
            expected={{ sessionId, digest: text(capture.digest) }} />
        ) : <div className="browser-panel-empty">
          <Glyph name="image" size={28} /><p>{t("This report contains no screenshots.")}</p>
        </div>}
      </div>
    </section>
  );
}
