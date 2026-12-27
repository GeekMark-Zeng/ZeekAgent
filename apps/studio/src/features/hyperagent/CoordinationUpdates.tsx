import { useState } from "react";
import { modelRecoveryMessage } from "../../../../../packages/client-core/model-recovery";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { useClient } from "../../state/client-context";
import { useTranscriptHistory } from "./use-transcript-history";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Glyph } from "../../../../../packages/design-system/ui";
import { CoordinatorReply } from "./CoordinationTranscript";
import { noticeActions, noticeTitles, type OpenNoticeObjective } from "./coordination-notices";
import { briefWorkspaceReport, briefWorkspaceSummary, workspacePreview, WorkspaceSessionLinks } from "./WorkspaceSummary";
import { WorkspaceReplyContent, workspaceReplyProse } from "./WorkspaceReplyContent";
import { ConfirmWorkspace } from "./ConfirmWorkspace";
import { openNoticeWorkspace } from "./workspace-navigation";

export function isProgressNotice(row: RecordValue) {
  return row.purpose === "stage" && record(row.source).kind === "workspace_report";
}

export function hasCoordinationUpdate(row: RecordValue, goal: string) {
  if (row.objective_id !== goal || !row.id) return false;
  switch (row.purpose) {
    case "milestone": {
      const source = record(row.source);
      return row.state === "recorded" && source.kind === "run" && number(source.count) > 0 &&
        ["checking", "rechecking", "repairing"].includes(text(source.milestone));
    }
    case "execution_summary":
      return row.state === "recorded" && records(row.execution_summary).length > 0;
    case "stage":
      if (isProgressNotice(row)) {
        return row.state === "recorded" && !!workspaceReplyProse(record(row.source).label);
      }
      return row.state === "recorded" && records(row.stage_previews).some(source => source.kind === "message");
    case "workspace_report": {
      const source = record(row.source);
      if (source.kind === "workspace_report" && source.report_kind === "needs_decision" &&
          (row.state === "pending" || row.state === "resolved")) return !!source.id;
      return row.state === "recorded" && !!workspaceReplyProse(source.label);
    }
    case "workspace_choice":
      return row.state === "pending" && !!record(row.source).id;
    case "approval":
    case "question":
    case "blocked":
      return row.state === "resolved" || (row.state === "pending" && !!record(row.source).id);
    default:
      return false;
  }
}

// Join the two records only when they describe the very same successful delivery.
// Keep the execution record for partial results, unsatisfied checks and other revisions.
export function completedDeliveries(rows: RecordValue[]) {
  const finals = new Map<string, RecordValue>();
  const pairs = new Map<string, RecordValue>();
  const key = (row: RecordValue) => JSON.stringify([row.objective_id, row.semantic_revision]);
  for (const row of rows) {
    if (row.purpose === "final" && row.state === "recorded" && row.id && row.semantic_revision) {
      finals.set(key(row), row);
    }
  }
  for (const row of rows) {
    if (row.purpose !== "execution_summary" || row.state !== "recorded" || !row.id) continue;
    const delivery = finals.get(key(row));
    const results = records(row.execution_summary);
    if (!delivery || !results.length || results.some(item =>
      item.status !== "completed" || item.verification_status !== "completed")) continue;
    pairs.set(text(row.id), delivery);
  }
  return pairs;
}

function interruptionReason(row: RecordValue) {
  const source = record(row.source);
  if (row.purpose !== "blocked" || row.state !== "pending" || source.kind !== "run" ||
      !source.workspace_id || !source.session_id) return;
  switch (source.label) {
    case "The model request failed.": return "model";
    case "Verification did not establish all requirements.": return "blocked";
    case "Verification found unresolved defects.": return "failed";
  }
}

// A blocked notice tracks the run version. The execution notice tracks the input revision.
// Fold only the redundant count emitted alongside the same single failed task.
export function interruptedSummaries(rows: RecordValue[]) {
  const aliases = new Map<string, string>();
  const candidates = new Map<string, RecordValue[]>();
  const key = (goal: unknown, source: RecordValue) =>
    JSON.stringify([goal, source.task_id, source.workspace_id, source.session_id]);
  for (const row of rows) {
    const source = record(row.source);
    if (!row.id || !row.objective_id || !source.task_id || !interruptionReason(row)) continue;
    const identity = key(row.objective_id, source);
    const group = candidates.get(identity) ?? [];
    group.push(row);
    candidates.set(identity, group);
  }
  if (!candidates.size) return aliases;
  for (const row of rows) {
    if (row.purpose !== "execution_summary" || row.state !== "recorded" || !row.id) continue;
    const results = records(row.execution_summary);
    if (results.length !== 1 || results[0].status !== "failed") continue;
    const group = candidates.get(key(row.objective_id, results[0]));
    if (group?.length !== 1) continue;
    const reason = interruptionReason(group[0]);
    const result = results[0];
    if (reason === "model" ? !!result.verification_issue :
      result.verification_status !== "incomplete" || result.verification_issue !== reason) continue;
    const gap = Date.parse(text(row.published_at)) - Date.parse(text(group[0].published_at));
    if (gap >= 0 && gap <= 2000) aliases.set(text(row.id), text(group[0].id));
  }
  return aliases;
}

const executionResults = [
  { status: "completed", label: "{count} completed" },
  { status: "failed", label: "{count} failed" },
  { status: "incomplete", label: "{count} unfinished" },
] as const;

export function executionTimeline(rows: RecordValue[]) {
  const lastFinish = new Map<string, number>();
  const latestSummary = new Map<string, number>();
  const decisions = new Set<string>();
  const assignment = (row: RecordValue) => {
    const source = record(row.source);
    return JSON.stringify([row.objective_id, source.task_id, source.run_id, source.generation]);
  };
  for (const row of rows) {
    if (row.purpose === "workspace_report" && row.state === "pending" &&
        record(row.source).report_kind === "needs_decision" && record(row.source).task_id)
      decisions.add(assignment(row));
    if (row.purpose !== "execution_summary" || row.state !== "recorded") continue;
    const when = Date.parse(text(row.published_at));
    const goal = text(row.objective_id);
    if (!goal || !Number.isFinite(when)) continue;
    for (const result of records(row.execution_summary)) {
      if (!result.task_id) continue;
      const key = JSON.stringify([goal, result.task_id]);
      lastFinish.set(key, Math.max(lastFinish.get(key) ?? 0, when));
      latestSummary.set(goal, Math.max(latestSummary.get(goal) ?? 0, when));
    }
  }
  return (row: RecordValue, detail: RecordValue) => {
    const when = Date.parse(text(row.published_at));
    const goal = text(row.objective_id);
    const key = JSON.stringify([goal, record(row.source).task_id]);
    return {
      settled: (lastFinish.get(key) ?? -1) >= when || decisions.has(assignment(row)) ||
        detail.id === goal && detail.closure === "completed",
      open: latestSummary.get(goal) === when && detail.id === goal && detail.closure === "open" &&
        !detail.review_required && detail.input_revision === row.semantic_revision,
    };
  };
}

function ExecutionUpdate({ row, open }: { row: RecordValue; open: boolean }) {
  const t = useTranslation();
  const results = records(row.execution_summary);
  const previews = records(row.stage_previews);
  if (previews.length && results.length === previews.length && results.every(result =>
    result.status === "completed" && result.verification_status === "not_applicable" && result.session_id &&
    previews.some(source => source.kind === "message" && source.id && source.task_id === result.task_id &&
      source.session_id === result.session_id && source.workspace_id === result.workspace_id))) {
    return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
      <StageFindings sources={previews} />
    </CoordinatorReply>;
  }
  const unverified = results.filter(result => result.verification_status === "incomplete");
  if (open && results.length === 1 && unverified[0]?.status === "completed" && unverified[0].session_id) {
    const issue = unverified[0].verification_issue;
    const message = issue === "failed" ? t("The workspace replied, but some required checks failed.")
      : issue === "blocked" ? t("The workspace replied, but I still need evidence for some requirements.")
      : issue === "stale" ? t("Some verification results are out of date. The current version still needs checking.")
      : t("I received the workspace result, but it hasn't passed formal verification yet.");
    return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
      <div className="markdown-body hyper-reply-excerpt">
        <p>{message}</p>
      </div>
      <WorkspaceSessionLinks sources={results} />
    </CoordinatorReply>;
  }
  const legacy = open && results.some(result => result.status === "completed" && !result.verification_status);
  return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
    <header className="hyper-reply-status">
      <Glyph name="checklist" size={15} /> <strong>{t("Workspace execution finished")}</strong>
    </header>
    {executionResults.map(({ status, label }) => {
      const group = results.filter(result => result.status === status);
      return group.length > 0 && (
        <div key={status} className="hyper-execution-result" data-status={status}>
          <small>{t(label).replace("{count}", String(group.length))}</small>
          {status === "completed" && unverified.length > 0 &&
            <span className="hyper-execution-warning">
              {t("Verification incomplete")}
              {group.length > 1 && <span data-no-i18n>
                {" · "}{unverified.map(item => text(item.workspace_name)).join(", ")}
              </span>}
            </span>}
          {status === "completed" && !unverified.length && legacy &&
            <span className="hyper-execution-warning">{t("Objective not yet accepted")}</span>}
          <WorkspaceSessionLinks sources={group} />
          {group.filter(result => !result.session_id).map(result =>
            <span key={text(result.task_id)} data-no-i18n>{text(result.workspace_name)}</span>)}
        </div>
      );
    })}
  </CoordinatorReply>;
}

function StageFindings({ sources }: { sources: RecordValue[] }) {
  // Notification excerpts are revision-pinned. A batch should not have to open
  // each workspace or load its full answer to show what actually changed.
  return <div className="hyper-stage-findings">{sources.map(source => {
    const body = briefWorkspaceReport(workspaceReplyProse(source.label))
      .replace(/(?:\*\*|\x60)/gu, "").replace(/^\s*[-*+]\s+/gmu, "").trim();
    const excerpt = briefWorkspaceSummary(workspacePreview(body, source.label), 126);
    return <section key={JSON.stringify([source.session_id, source.id, source.version])}>
      <WorkspaceSessionLinks sources={[source]} />
      {excerpt && <p className="hyper-reply-excerpt" data-no-i18n>{excerpt}</p>}
    </section>;
  })}</div>;
}

function StageUpdate({ row, epoch }: { row: RecordValue; epoch: string }) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const previews = records(row.stage_previews).filter(source => source.kind === "message");
  const canExpand = number(row.source_count) > previews.length;
  const sources = useTranscriptHistory("listHyperNotificationSources", {
    path: { notification_id: text(row.id) }, query: { limit: 200 },
  }, canExpand && expanded, JSON.stringify([epoch, row.semantic_revision]));
  const links = expanded && sources.loaded && !sources.error
    ? sources.rows.map(item => record(item.source)).filter(source => source.kind === "message")
    : previews;
  return <>
    {row.source_count !== 1 && <strong>{t("Workspace results")}</strong>}
    {previews.length === 1 && <WorkspaceReplyContent source={previews[0]} brief
      fallback={text(previews[0].label)} />}
    {previews.length > 1 ? <StageFindings sources={links} /> : <WorkspaceSessionLinks sources={links} />}
    {expanded && sources.hasOlder && <button type="button" className="text-button hyper-reply-link"
      disabled={sources.loadingOlder} onClick={() => void sources.loadOlder()}>
      {t(sources.loadingOlder ? "Loading…" : "Load more workspaces")}
    </button>}
    {expanded && sources.olderError && <small role="status">{t("Could not load older messages. Try again.")}</small>}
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

function MilestoneReply({ row }: { row: RecordValue }) {
  const t = useTranslation();
  const source = record(row.source);
  const count = number(source.count);
  const message = {
    checking: count === 1
      ? t("One file changed. I'm checking the work against your requirements.")
      : t("{count} files changed. I'm checking the work against your requirements."),
    rechecking: count === 1
      ? t("One check is blocked. I'm checking it again.")
      : t("{count} checks are blocked. I'm checking them again."),
    repairing: count === 1
      ? t("The review found one issue. Work on the fix has started.")
      : t("The review found {count} issues. Work on the fixes has started."),
  }[text(source.milestone)]?.replace("{count}", String(count));
  return <CoordinatorReply id={"notice-" + text(row.id)} sentAt={text(row.published_at)}>
    <p>{message}</p>
    <WorkspaceSessionLinks sources={[source]} />
  </CoordinatorReply>;
}

export function CoordinationUpdate({ row, openObjective, epoch, settled, open, choice, batch }: {
  row: RecordValue;
  epoch: string;
  openObjective?: OpenNoticeObjective;
  settled: boolean;
  open: boolean;
  choice?: RecordValue;
  batch?: boolean;
}) {
  if (row.purpose === "execution_summary") return <ExecutionUpdate row={row} open={open} />;
  if (row.purpose === "milestone") return <MilestoneReply row={row} />;
  if (row.purpose === "workspace_choice" && row.state === "pending" && openObjective && choice) {
    const source = record(row.source);
    const candidates = records(choice.candidates);
    if (choice.state === "needs_choice" && !choice.existing_task_required && !source.workspace_id &&
      source.kind === "target" && choice.id === source.id && choice.objective_id === row.objective_id &&
      number(choice.version) > 0 && source.version === choice.version && candidates.length === 1 &&
      candidates[0].id && candidates[0].name && candidates[0].root_path) {
      return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
        <ConfirmWorkspace key={JSON.stringify([epoch, choice.id, choice.version, candidates[0].id])}
          choice={choice} candidate={candidates[0]} epoch={epoch} openObjective={openObjective} batch={batch} />
      </CoordinatorReply>;
    }
  }
  return <WorkspaceUpdate row={row} openObjective={openObjective} epoch={epoch} settled={settled} />;
}

function WorkspaceUpdate({ row, openObjective, epoch, settled }: {
  row: RecordValue; openObjective?: OpenNoticeObjective; epoch: string; settled: boolean;
}) {
  const t = useTranslation();
  const client = useClient();
  const source = record(row.source);
  const kind = text(source.kind);
  const resolved = row.state === "resolved";
  const report = kind === "workspace_report";
  const result = report && source.report_kind === "result";
  const title = kind === "target" && source.workspace_id
    ? "Choose the original task" : noticeTitles[text(row.purpose)];
  const action = kind === "target" ? title : noticeActions[kind] || "Open session";
  const canOpen = !resolved && (kind === "target" ? !!openObjective : !!source.workspace_id && !!source.session_id);
  const label = report ? workspaceReplyProse(source.label) : text(source.label);
  function openSource() {
    if (kind === "target") openObjective?.(text(row.objective_id), { kind: "target", id: text(source.id) });
    else openNoticeWorkspace(client, source);
  }
  const recovery = !resolved && row.purpose === "blocked" && kind === "run"
    ? modelRecoveryMessage(label) : "";
  if (recovery) return <CoordinatorReply id={'notice-' + text(row.id)} sentAt={text(row.published_at)}>
    <p>{t(recovery)}</p>
    {canOpen && <WorkspaceSessionLinks sources={[source]} />}
  </CoordinatorReply>;
  const interruption = interruptionReason(row);
  if (interruption) return <CoordinatorReply id={'notice-' + text(row.id)} sentAt={text(row.published_at)}>
    <p>{interruption === "blocked" ? t("I couldn't verify every requirement with the available evidence.")
      : interruption === "failed" ? t("The checks found issues that still need fixing.")
      : t("I couldn't finish the task because the model request failed. You can check the work so far in the workspace conversation.")}</p>
    <WorkspaceSessionLinks sources={[source]} />
  </CoordinatorReply>;
  if (kind === "target" && canOpen) {
    const workspace = text(source.workspace_name);
    const request = briefWorkspaceSummary(label);
    return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
      <div className="hyper-target-request">
        <span>{t(source.workspace_id ? "Which task should I continue?" : "Which workspace should I use?")}</span>
        {(request || workspace) && <span data-no-i18n>
          {workspace && <strong>{workspace}</strong>}
          {workspace && request && " · "}
          {request}
        </span>}
        <button type="button" className="text-button hyper-reply-link" onClick={openSource}
          aria-description={request || workspace || undefined}>
          <Glyph name="folder" size={15} />
          {t(action)} <Glyph name="right" size={13} />
        </button>
      </div>
    </CoordinatorReply>;
  }
  if (result || isProgressNotice(row)) return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
    <WorkspaceReplyContent source={source} fallback={label} brief />
    {!!source.id && <div className="hyper-update-meta">
      <WorkspaceSessionLinks sources={[source]} />
      {result && !settled && <span className="hyper-muted">{t("Awaiting acceptance")}</span>}
    </div>}
  </CoordinatorReply>;
  return <CoordinatorReply id={`notice-${text(row.id)}`} sentAt={text(row.published_at)}>
    {row.purpose === "stage" ? <StageUpdate row={row} epoch={epoch} /> : <>
      <div className="markdown-body hyper-reply-excerpt">
        <p><strong>{t(title)}</strong>{!!source.workspace_name && <>
          {" · "}<span data-no-i18n>{text(source.workspace_name)}</span>
        </>}
        {resolved && <> · {t("Resolved")}</>}</p>
        {report ? <WorkspaceReplyContent source={source} fallback={label} brief /> :
          !!label && <p data-no-i18n>{briefWorkspaceSummary(label)}</p>}
      </div>
      {report ? <WorkspaceSessionLinks sources={[source]} /> : canOpen &&
        <button type="button" className="text-button hyper-reply-link" onClick={openSource}>
        {t(action)} <Glyph name="right" size={13} />
      </button>}
    </>}
  </CoordinatorReply>;
}
