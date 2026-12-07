import { useState } from "react";
import { useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { CoordinatorReply } from "./CoordinationTranscript";
import { noticeActions, noticeTitles, type OpenNoticeObjective } from "./NotificationInbox";
import { briefWorkspaceSummary, WorkspaceSessionLinks } from "./WorkspaceSummary";
import { openNoticeWorkspace } from "./workspace-navigation";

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
  const [expanded, setExpanded] = useState(false);
  const previews = records(row.stage_previews).filter(source => source.kind === "message");
  const canExpand = number(row.source_count) > previews.length;
  const sources = useQuery("listHyperNotificationSources", {
    path: { notification_id: text(row.id) }, query: { limit: 200 },
  }, canExpand && expanded);
  const links = expanded && sources.loaded && !sources.error
    ? sources.rows.map(item => record(item.source)).filter(source => source.kind === "message")
    : previews;
  return <>
    <strong>{t("Workspace results")}</strong>
    {number(row.source_count) === 1 && !!previews[0]?.label &&
      <p className="hyper-reply-excerpt" data-no-i18n>{briefWorkspaceSummary(previews[0].label)}</p>}
    <WorkspaceSessionLinks sources={links} />
    {expanded && sources.error && <small role="status">{t("Source unavailable")}</small>}
    {expanded && !sources.loaded && !sources.error && <small role="status">{t("Loading…")}</small>}
    {canExpand && <button type="button" className="text-button hyper-reply-link" aria-expanded={expanded}
      onClick={() => {
        if (!expanded && sources.error) void sources.reload().catch(() => {});
        setExpanded(!expanded);
      }}>
      <Glyph name={expanded ? "caret" : "chevron"} size={12} />
      {t(expanded ? "Show fewer workspaces" : "Show more workspaces")}
    </button>}
  </>;
}

export function CoordinationUpdate({ row, openObjective }: {
  row: RecordValue;
  openObjective?: OpenNoticeObjective;
}) {
  const t = useTranslation();
  const client = useClient();
  const source = record(row.source);
  const kind = text(source.kind);
  const resolved = row.state === "resolved";
  const report = kind === "workspace_report";
  const result = report && source.report_kind === "result";
  const title = kind === "target" && source.workspace_id ? "Choose the original task"
    : result ? "Workspace results" : noticeTitles[text(row.purpose)];
  const action = kind === "target" ? title : noticeActions[kind] || "Open session";
  const canOpen = !resolved && (kind === "target" ? !!openObjective : !!source.session_id);
  function openSource() {
    if (kind === "target") openObjective?.(text(row.objective_id), { kind: "target", id: text(source.id) });
    else openNoticeWorkspace(client, source);
  }
  return <CoordinatorReply id={`notice-${text(row.id)}`} instant={text(row.published_at)}>
    {row.purpose === "stage" ? <StageUpdate row={row} /> : <>
      <div className="markdown-body hyper-reply-excerpt">
        <p><strong>{t(title)}</strong>{!!source.workspace_name && <>
          {" · "}<span data-no-i18n>{text(source.workspace_name)}</span>
        </>}{result && <> · <span>{t("Awaiting acceptance")}</span></>}
        {resolved && <> · {t("Resolved")}</>}</p>
        {!!source.label && <p data-no-i18n>{briefWorkspaceSummary(source.label)}</p>}
      </div>
      {report ? <WorkspaceSessionLinks sources={[source]} /> : canOpen &&
        <button type="button" className="text-button hyper-reply-link" onClick={openSource}>
        {t(action)} <Glyph name="right" size={13} />
      </button>}
    </>}
  </CoordinatorReply>;
}
