import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient, type ClientContext } from "../../state/client-context";
import { number, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";

export function openBrowserReport(client: ClientContext, task: RecordValue, report: RecordValue) {
  client.selectWorkspace(text(task.workspace_id));
  client.selectSession(text(task.session_id), {
    kind: "browser_report", id: text(report.process_id), runId: text(report.run_id),
    generation: number(report.generation), reportId: text(report.report_artifact_id),
  });
}

export function BrowserReportLink({ task, report }: { task: RecordValue; report: RecordValue }) {
  const client = useClient();
  const t = useTranslation();
  if (!task.workspace_id || !task.session_id || !report.report_artifact_id) return null;
  return (
    <button type="button" className="text-button" onClick={() => openBrowserReport(client, task, report)}>
      <Glyph name="image" size={14} /> {t("View verification screenshots")}
    </button>
  );
}
