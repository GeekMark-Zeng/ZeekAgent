import { useTranslation } from "../../../../../packages/design-system/i18n";
import type { ConversationSource } from "../../state/client-context";
import { Glyph } from "../../../../../packages/design-system/ui";
import { ArtifactPreview } from "../conversation/ArtifactPreview";
import { usePanelVisible } from "../docking/panel-visibility";
import { useVerificationBrowserState } from "./use-verification-browser-state";
import { RecordedScreenshots } from "./RecordedScreenshots";

export function VerificationPreview({ sessionId, report }: {
  sessionId: string;
  report?: Extract<ConversationSource, { kind: "browser_report" }>;
}) {
  if (report) return <RecordedScreenshots key={report.reportId} sessionId={sessionId} report={report} />;
  return <LatestScreenshot sessionId={sessionId} />;
}

function LatestScreenshot({ sessionId }: { sessionId: string }) {
  const t = useTranslation();
  const visible = usePanelVisible();
  const state = useVerificationBrowserState(sessionId);
  const shot = state?.screenshots
    ?.filter((item) => item.session_id === sessionId)
    .at(-1);
  return (
    <section className="browser-panel" aria-label={t("Verification preview")}>
      <div className="browser-panel-surface">
        {shot ? (
          visible && (
            <ArtifactPreview
              key={shot.artifact_id}
              id={shot.artifact_id}
              image
            />
          )
        ) : (
          <div className="browser-panel-empty">
            <Glyph name="image" size={28} />
            <strong>{t("Verification preview")}</strong>
            <p>{t("Screenshots from browser verification appear here.")}</p>
          </div>
        )}
      </div>
    </section>
  );
}
