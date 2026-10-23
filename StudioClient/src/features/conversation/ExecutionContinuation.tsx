import type { RecordValue } from "../../state/records";
import { useTranslation } from "../../i18n";
import { MessageView } from "./MessageView";
import "./execution-delivery.css";

export function ExecutionContinuation({ message }: { message?: RecordValue }) {
  const t = useTranslation();
  return (
    <section
      className="execution-continuation"
      aria-label={t("Task continued")}
    >
      {message ? (
        <>
          <div className="execution-continuation-label">
            {t("Stage update")}
          </div>
          <MessageView message={message} hideTools />
          <p>{t("Subsequent instructions continued this task.")}</p>
        </>
      ) : (
        <p>
          {t(
            "This stage continued with your next instruction without a separate final answer.",
          )}
        </p>
      )}
    </section>
  );
}
