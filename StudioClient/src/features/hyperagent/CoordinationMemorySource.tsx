import { useState } from "react";
import { useTranslation } from "../../i18n";
import { useQuery } from "../../state/queries";
import { number, record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";

export function CoordinationInstruction({ basis }: { basis: RecordValue }) {
  const t = useTranslation();
  const page = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: text(basis.objective_id) }, query: { input_revision: number(basis.input_revision) },
  });
  if (page.error) return <p role="alert">{page.error.message}</p>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const source = page.rows.find(row => row.id === basis.input_id && row.input_revision === basis.input_revision);
  return source ? <blockquote data-no-i18n>{text(source.text)}</blockquote> : <p>{t("Source unavailable")}</p>;
}

export function CoordinationMemorySource({ source }: { source: RecordValue }) {
  const t = useTranslation();
  const memory = useQuery("getHyperMemory", { path: { memory_id: text(source.resource_id) } });
  const [original, setOriginal] = useState(false);
  if (memory.error) return <p role="alert">{memory.error.message}</p>;
  if (!memory.loaded) return <p role="status">{t("Loading…")}</p>;
  const row = memory.row;
  if (row.id !== source.resource_id || row.version !== source.version || row.status !== "active" ||
    row.source_available === false) return <p>{t("Source unavailable")}</p>;
  return <div className="hyper-basis-quote">
    <p data-no-i18n>{text(row.content)}</p>
    <button type="button" className="text-button" aria-expanded={original} onClick={() => setOriginal(!original)}>
      <Glyph name={original ? "caret" : "chevron"} size={12} />{t("Original instruction")}
    </button>
    {original && <CoordinationInstruction basis={record(row.basis)} />}
  </div>;
}
