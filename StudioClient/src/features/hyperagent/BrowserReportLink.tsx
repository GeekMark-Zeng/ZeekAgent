import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";

export function BrowserReportLink({ task, report }: { task: RecordValue; report: RecordValue }) {
  const { selectWorkspace, selectSession } = useClient();
  const t = useTranslation();
  if (!task.workspace_id || !task.session_id || !report.report_artifact_id) return null;
  return (
    <button type="button" className="text-button" onClick={() => {
      selectWorkspace(text(task.workspace_id));
      selectSession(text(task.session_id), {
        kind: "browser_report", id: text(report.process_id), runId: text(report.run_id),
        generation: number(report.generation), reportId: text(report.report_artifact_id),
      });
    }}>
      <Glyph name="image" size={14} /> {t("View verification screenshots")}
    </button>
  );
}
