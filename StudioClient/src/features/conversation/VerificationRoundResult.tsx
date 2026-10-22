import { MarkdownMessage } from "../../MarkdownMessage";
import { useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";

export function roundResult(message: RecordValue) {
  return records(message.content_blocks)
    .map((block) => record(block.data))
    .find((data) => data.kind === "verification_round_result");
}

export function VerificationRoundResult({ data }: { data: RecordValue }) {
  const t = useTranslation();
  const checks = records(data.checks);
  return (
    <section
      className="verification-round-result"
      aria-label={t("Round result: verification incomplete")}
    >
      <strong>{t("Round result: verification incomplete")}</strong>
      <p>{t("Changes are saved, but required verification is incomplete.")}</p>
      {checks.length > 0 && (
        <ul>
          {checks.map((check) => (
            <li key={text(check.name)}>
              <span className="verification-round-check">
                <span data-no-i18n>{text(check.name)}</span>
                <span>{t(text(check.status))}</span>
              </span>
              {text(check.answer) && (
                <MarkdownMessage text={text(check.answer)} />
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">
        {t(
          "This result is retained for this round. Finishing records the missing checks; it does not mark them as passed.",
        )}
      </p>
      {text(data.reason) && (
        <details>
          <summary>{t("Why verification stopped")}</summary>
          <MarkdownMessage text={text(data.reason)} />
        </details>
      )}
    </section>
  );
}
