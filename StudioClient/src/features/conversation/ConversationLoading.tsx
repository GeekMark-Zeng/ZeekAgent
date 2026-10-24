import { useTranslation } from "../../i18n";
import { Button, Glyph } from "../../ui";
import { ActivityIndicator } from "./ActivityIndicator";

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
      aria-label={t("Loading conversation")}
    >
      <div className="conversation-loading-heading">
        {error ? <Glyph name="warning" size={16} /> : <ActivityIndicator />}
        <span>
          {t(
            error ? "Unable to load the conversation." : "Loading conversation",
          )}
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
