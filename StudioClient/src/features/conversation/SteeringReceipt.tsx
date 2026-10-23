import { useTranslation } from "../../i18n";
import { text, type RecordValue } from "../../state/records";
import "./execution-delivery.css";

export function SteeringReceipt({ receipt }: { receipt: RecordValue }) {
  const t = useTranslation();
  const unapplied = ["rejected", "superseded"].includes(text(receipt.status));
  return (
    <p
      className="steering-receipt"
      role="status"
      aria-label={t("Steering receipt")}
    >
      {t(
        unapplied
          ? "This update was received but was not applied to the task."
          : "Received. This update is part of the current task.",
      )}
    </p>
  );
}
