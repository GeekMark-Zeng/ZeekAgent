import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button, Glyph } from "../../../../../packages/design-system/ui";

export function ConversationLoading({
  error,
  onRetry,
}: {
  error?: string;
  onRetry?: () => void;
}) {
  const t = useTranslation();
  return (
    <div
      className="conversation-loading"
      role={error ? "alert" : "status"}
      aria-label={t("Loading session")}
    >
      <div className="conversation-loading-heading">
        <Glyph name={error ? "warning" : "chat"} size={16} />
        <span className={!error ? "activity-loading" : undefined}>
          {t(error ? "Unable to load the session." : "Loading session")}
        </span>
      </div>
      {error ? (
        <>
          <p>{error}</p>
          {onRetry && (
            <Button icon="refresh" onClick={onRetry}>
              {t("Retry")}
            </Button>
          )}
        </>
      ) : (
        <div className="conversation-loading-preview" aria-hidden="true">
          <i className="conversation-loading-user" />
          <i />
          <i />
          <i />
        </div>
      )}
    </div>
  );
}
