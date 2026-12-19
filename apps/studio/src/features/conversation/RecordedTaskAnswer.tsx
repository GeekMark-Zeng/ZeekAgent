import { useTranslation } from "../../../../../packages/design-system/i18n";
import { text, type RecordValue } from "../../../../../packages/client-core/records";

const resultText: Record<string, string> = {
  ready:
    "The assigned work was delivered for review. Overall acceptance is still separate.",
  passed:
    "This check reported a pass. Overall acceptance is decided by the verification process.",
  failed: "This task reported issues that still need attention.",
  blocked:
    "This task remains blocked. Required evidence or prerequisites are still missing.",
  skipped: "This check was skipped; it does not establish a passing result.",
};

export function RecordedTaskAnswer({ report }: { report: RecordValue }) {
  const t = useTranslation();
  return (
    <div className="recorded-task-answer">
      <p className="muted small">{t("Result based on the recorded report")}</p>
      <p>
        {t(
          resultText[text(report.status)] ||
            "This task returned a report without a verification verdict.",
        )}
      </p>
    </div>
  );
}
