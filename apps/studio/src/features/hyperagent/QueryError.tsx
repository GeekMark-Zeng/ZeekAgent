import { useTranslation } from "../../../../../packages/design-system/i18n";
import { Button } from "../../../../../packages/design-system/ui";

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
