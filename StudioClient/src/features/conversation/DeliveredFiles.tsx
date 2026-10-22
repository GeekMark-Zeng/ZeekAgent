import { useState } from "react";
import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { DeliveredFilePreview } from "./DeliveredFilePreview";
import "./execution-delivery.css";

export function DeliveredFiles({ delivery }: { delivery: RecordValue }) {
  const t = useTranslation();
  const [selected, setSelected] = useState<RecordValue>();
  // File states always retain a digest, even when their preview artifact is unavailable.
  // Implicit directories in older receipts have neither digests nor file artifact references.
  const files = records(delivery.files).filter((file) =>
    [
      "before_hash",
      "after_hash",
      "before_artifact_id",
      "after_artifact_id",
    ].some((key) => !!text(file[key])),
  );
  if (!files.length) return null;
  return (
    <section className="delivered-files" aria-label={t("Changed artifacts")}>
      <header>
        <Glyph name="files" size={16} />
        <strong>{t("Changed artifacts")}</strong>
        <span data-no-i18n>{files.length}</span>
      </header>
      <ul>
        {files.map((file) => (
          <li key={text(file.path)}>
            <button
              type="button"
              className="delivered-file"
              onClick={() => setSelected(file)}
            >
              <Glyph name="file" size={15} />
              <span className="delivered-file-path" data-no-i18n>
                {text(file.path)}
              </span>
              <span className={`delivered-file-kind ${text(file.kind)}`}>
                {t(
                  file.kind === "add"
                    ? "Added"
                    : file.kind === "delete"
                      ? "Deleted"
                      : "Modified",
                )}
              </span>
              <Glyph name="chevron" size={12} />
            </button>
          </li>
        ))}
      </ul>
      {selected && (
        <DeliveredFilePreview
          file={selected}
          onClose={() => setSelected(undefined)}
        />
      )}
    </section>
  );
}
