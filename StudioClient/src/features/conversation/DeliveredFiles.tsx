import { useId, useState } from "react";
import { useTranslation } from "../../i18n";
import { records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { DeliveredFilePreview } from "./DeliveredFilePreview";
import "./execution-delivery.css";

export function DeliveredFiles({ delivery }: { delivery: RecordValue }) {
  const t = useTranslation();
  const [selected, setSelected] = useState<RecordValue>();
  const [expanded, setExpanded] = useState(false);
  const listId = useId();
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
      <ul id={listId}>
        {(expanded ? files : files.slice(0, 3)).map((file) => (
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
              {typeof file.added_lines === "number" &&
              typeof file.deleted_lines === "number" ? (
                <span className="delivered-file-stats" data-no-i18n>
                  <span className="added">+{file.added_lines}</span>
                  <span className="deleted">-{file.deleted_lines}</span>
                </span>
              ) : (
                <span
                  className="delivered-file-stats unavailable"
                  title={t("Line changes unavailable for this snapshot")}
                >
                  —
                </span>
              )}
              <Glyph name="chevron" size={12} />
            </button>
          </li>
        ))}
      </ul>
      {files.length > 3 && (
        <button
          type="button"
          className="delivered-files-toggle"
          aria-expanded={expanded}
          aria-controls={listId}
          onClick={() => setExpanded((value) => !value)}
        >
          {expanded
            ? t("Show fewer files")
            : t("Show {count} more files").replace(
                "{count}",
                String(files.length - 3),
              )}
          <Glyph
            name="chevron"
            size={12}
            className={expanded ? "files-chevron expanded" : "files-chevron"}
          />
        </button>
      )}
      {selected && (
        <DeliveredFilePreview
          file={selected}
          onClose={() => setSelected(undefined)}
        />
      )}
    </section>
  );
}
