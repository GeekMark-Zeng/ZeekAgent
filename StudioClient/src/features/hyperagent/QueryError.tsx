import { useTranslation } from "../../i18n";
import { Button } from "../../ui";

export function QueryError({
  message,
  retry,
  busy = false,
}: {
  message: string;
  retry: () => Promise<unknown>;
  busy?: boolean;
}) {
  const t = useTranslation();
  return (
    <div className="hyper-read-error" role="alert">
      <span>{t(message)}</span>
      <Button icon="refresh" disabled={busy} onClick={() => void retry().catch(() => {})}>
        {t("Retry")}
      </Button>
    </div>
  );
}
