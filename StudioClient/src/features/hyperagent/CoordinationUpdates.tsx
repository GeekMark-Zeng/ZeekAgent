import { useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { CoordinatorReply } from "./CoordinationTranscript";
import { noticeActions, noticeTitles, openNoticeWorkspace, StageSources, type OpenNoticeObjective } from "./NotificationInbox";

export function hasCoordinationUpdate(row: RecordValue, goal: string) {
  if (row.objective_id !== goal || !row.id) return false;
  switch (row.purpose) {
    case "stage":
      return row.state === "recorded" && records(row.stage_previews).some(source => source.kind === "message");
    case "workspace_report":
      return row.state === "recorded" && !!record(row.source).label;
    case "approval":
    case "question":
    case "workspace_choice":
    case "blocked":
      return row.state === "resolved" || (row.state === "pending" && !!record(row.source).id);
    default:
      return false;
  }
}

function StageUpdate({ row }: { row: RecordValue }) {
  const t = useTranslation();
  const client = useClient();
  const [expanded, setExpanded] = useState(false);
  const previews = records(row.stage_previews).filter(source => source.kind === "message");
  const total = number(row.source_count);
  const canExpand = total > previews.length;
  return <>
    <strong>{t("Workspace results")}</strong>
    {canExpand && expanded ? <StageSources stage={row} inline /> : (
      <ul className="hyper-reply-sources">
        {previews.map(source => <li key={`${text(source.id)}-${number(source.version)}`}>
          <button type="button" className="text-button hyper-reply-link" onClick={() => openNoticeWorkspace(client, source)}
            aria-label={`${text(source.workspace_name)} · ${t("Open final reply")}`}>
            <Glyph name="chat" size={14} /><strong data-no-i18n>{text(source.workspace_name)}</strong>
            <Glyph name="right" size={13} />
          </button>
          {!!source.label && <p className="hyper-reply-excerpt" data-no-i18n>{text(source.label)}</p>}
        </li>)}
      </ul>
    )}
    {canExpand && <button type="button" className="text-button hyper-reply-link" aria-expanded={expanded}
      onClick={() => setExpanded(!expanded)}>
      <Glyph name={expanded ? "caret" : "chevron"} size={12} />
      {t("Workspace results")} ({total})
    </button>}
  </>;
}

export function CoordinationUpdate({ row, openObjective, openReport }: {
  row: RecordValue;
  openObjective?: OpenNoticeObjective;
  openReport: (source: RecordValue, showReview: boolean) => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const source = record(row.source);
  const kind = text(source.kind);
  const resolved = row.state === "resolved";
  const dialog = kind === "workspace_report";
  const result = dialog && source.report_kind === "result";
  const title = kind === "target" && source.workspace_id ? "Choose the original task"
    : result ? "Workspace results" : noticeTitles[text(row.purpose)];
  const action = kind === "target" ? title : dialog ? "Open workspace report" : noticeActions[kind] || "Open session";
  const canOpen = !resolved && (kind === "target" ? !!openObjective : !!source.session_id);
  function openSource() {
    if (dialog) openReport(source, !result);
    else if (kind === "target") openObjective?.(text(row.objective_id), { kind: "target", id: text(source.id) });
    else openNoticeWorkspace(client, source);
  }
  return <CoordinatorReply id={`notice-${text(row.id)}`} instant={text(row.published_at)}>
    {row.purpose === "stage" ? <StageUpdate row={row} /> : <>
      <div className="markdown-body hyper-reply-excerpt">
        <p><strong>{t(title)}</strong>{!!source.workspace_name && <>
          {" · "}<span data-no-i18n>{text(source.workspace_name)}</span>
        </>}{result && <> · <span>{t("Awaiting acceptance")}</span></>}
        {resolved && <> · {t("Resolved")}</>}</p>
        {!!source.label && <p data-no-i18n>{text(source.label)}</p>}
      </div>
      {canOpen && <button type="button" className="text-button hyper-reply-link"
        aria-haspopup={dialog ? "dialog" : undefined} onClick={openSource}>
        {t(action)} <Glyph name="right" size={13} />
      </button>}
    </>}
  </CoordinatorReply>;
}
