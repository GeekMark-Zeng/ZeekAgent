import { useState, type ReactNode } from "react";
import { useTranslation } from "../../i18n";
import { record, records, text, type RecordValue } from "../../state/records";
import { Badge } from "../../ui";
import { MarkdownMessage } from "../../MarkdownMessage";

export function StageRecord({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const t = useTranslation();
  return (
    <section className="message-stage-record">
      <p>{t(label)}</p>
      <button
        type="button"
        className="link-button"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        {t(open ? "Hide stage record" : "Show stage record")}
      </button>
      {open && children}
    </section>
  );
}

export function VerificationProgress({ block }: { block: RecordValue }) {
  const t = useTranslation();
  const data = record(block.data);
  const status =
    text(data.status) ||
    text(block.text).match(
      /^Verification (completed|failed|blocked|incomplete|unstable):/,
    )?.[1];
  const label =
    status === "completed"
      ? "Verification passed; preparing the final response."
      : status
        ? "Verification remains unresolved; progress is saved."
        : "Verification stage record.";
  return (
    <>
      <StageRecord label={label}>
        <MarkdownMessage text={text(block.text)} />
      </StageRecord>
      {records(data.checks).length > 0 && (
        <ul>
          {records(data.checks).map((check, index) => (
            <li key={index}>
              <span data-no-i18n>{text(check.name)}</span>{" "}
              <Badge>{t(text(check.status))}</Badge>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
