import { useState } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useQuery } from "../../state/queries";
import { number, record, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { OriginalReport } from "./WorkspaceReports";

export function CoordinationInstruction({ basis }: { basis: RecordValue }) {
  const t = useTranslation();
  const page = useQuery("listHyperObjectiveInputs", {
    path: { objective_id: text(basis.objective_id) },
    query: { input_revision: number(basis.input_revision), plan_view: "summary" },
  });
  if (page.error) return <p role="alert">{page.error.message}</p>;
  if (!page.loaded) return <p role="status">{t("Loading…")}</p>;
  const source = page.rows.find(row => row.id === basis.input_id && row.input_revision === basis.input_revision);
  return source ? <blockquote data-no-i18n>{text(source.text)}</blockquote> : <p>{t("Source unavailable")}</p>;
}

export function MemoryBasis({ basis }: { basis: RecordValue }) {
  const t = useTranslation();
  const [open, setOpen] = useState(false);
  const report = record(basis.report);
  return <>
    <button type="button" className="text-button" aria-expanded={open} onClick={() => setOpen(!open)}>
      <Glyph name={open ? "caret" : "chevron"} size={12} />{t(report.id ? "Source report" : "Original instruction")}
    </button>
    {open && (report.id ? <OriginalReport goal={text(basis.objective_id)} source={report}
      passage={[number(basis.start_offset), number(basis.end_offset)]} /> : <CoordinationInstruction basis={basis} />)}
  </>;
}

export function CoordinationMemorySource({ source }: { source: RecordValue }) {
  const t = useTranslation();
  const memory = useQuery("getHyperMemory", { path: { memory_id: text(source.resource_id) } });
  if (memory.error) return <p role="alert">{memory.error.message}</p>;
  if (!memory.loaded) return <p role="status">{t("Loading…")}</p>;
  const row = memory.row;
  if (row.id !== source.resource_id || row.version !== source.version || row.status !== "active" ||
    row.source_available === false) return <p>{t("Source unavailable")}</p>;
  return <div className="hyper-basis-quote">
    <p data-no-i18n>{text(row.content)}</p>
    <MemoryBasis basis={record(row.basis)} />
  </div>;
}
