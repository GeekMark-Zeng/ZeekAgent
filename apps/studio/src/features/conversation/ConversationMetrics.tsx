import { useTranslation } from "../../../../../packages/design-system/i18n";
import { ContextStatus, type ContextStatusView } from "./ContextStatus";
import { OutputRateStatus } from "./OutputRateStatus";
import "./conversation-metrics.css";

export function ConversationMetrics({ view }: { view: ContextStatusView }) {
  const t = useTranslation();
  const scope = `${view.endpoint}:${view.sessionId}`;
  return (
    <div
      className="conversation-metrics"
      role="group"
      aria-label={t("Session metrics")}
    >
      <ContextStatus key={scope} view={view} />
      <OutputRateStatus key={`rate:${scope}`} view={view} />
    </div>
  );
}
