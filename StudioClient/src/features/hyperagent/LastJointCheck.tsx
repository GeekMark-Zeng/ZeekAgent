import { useEffect, useRef, useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { jointResult, type ReportSource } from "./acceptance-markdown";
import { ReportReader } from "./AcceptanceReport";

export function LastJointCheck({ goal, item }: { goal: string; item: RecordValue }) {
  const { api, notice } = useClient();
  const t = useTranslation();
  const attempt = record(item.last_joint_attempt), check = record(attempt.check);
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<ReportSource | null>(null);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
  if (!attempt.process_id || !item.owner_task_id) return null;
  async function show() {
    const task = text(item.owner_task_id);
    setBusy(true);
    try {
      const row = record(await api.read("getHyperTask", {
        path: { task_id: task }, query: { objective_id: goal },
      }, true));
      if (!mounted.current) return;
      if (row.id !== task || row.objective_id !== goal || !row.session_id || !row.workspace_id ||
          row.run_id !== attempt.run_id || record(row.execution).generation !== attempt.generation)
        throw Error("Source unavailable");
      setReport({ kind: "joint", task: row, attempt });
    } catch (cause) {
      if (mounted.current) notice(t(cause instanceof Error ? cause.message : String(cause)));
    } finally { if (mounted.current) setBusy(false); }
  }
  return <div className="hyper-last-joint" data-failed={check.status === "failed"}>
    <span><Glyph name={check.status === "failed" ? "warning" : "activity"} size={13} />
      {t("Last joint check")} · {jointResult(check, t)}</span>
    <button type="button" className="text-button" disabled={busy} onClick={() => void show()}>
      {t(check.status === "failed" ? "View failed step" : "View evidence")} <Glyph name="right" size={12} />
    </button>
    {report && <ReportReader source={report} close={() => setReport(null)} />}
  </div>;
}
