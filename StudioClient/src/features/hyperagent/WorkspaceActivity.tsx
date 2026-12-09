import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Localized, useTranslation } from "../../i18n";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../state/records";
import { Button, Glyph, IconButton } from "../../ui";
import { WorkspaceInstruction } from "../shared/WorkspaceInstruction";
import { resolveWorkspaceChoice, WorkspaceTargets, type WorkspaceReply } from "./WorkspaceTargets";
import { WorkspaceExecution } from "./WorkspaceExecution";
import { WorkspaceReplyContent } from "./WorkspaceReplyContent";
import { TaskControls } from "./TaskControls";
import { TaskDetail } from "./WorkItemQueue";
import { activityAppearance, activityLabels } from "./work-item-activity";
import { useTranscriptHistory } from "./use-transcript-history";
import { openNoticeWorkspace } from "./workspace-navigation";
import "./workspace-activity.css";

export type ActivitySelection = {
  kind: "task" | "target";
  id: string;
  goal: string;
  title: string;
};

function ActivityDate({ value, day = false }: { value: unknown; day?: boolean }) {
  const { preferences } = usePreferences();
  const t = useTranslation();
  const valueText = text(value);
  const date = new Date(valueText);
  if (!Number.isFinite(date.getTime())) return null;
  const label = day
    ? (date.toDateString() === new Date().toDateString() ? t("Today") : date.toLocaleDateString(preferences.language, {
        weekday: "long", month: "short", day: "numeric",
        ...(date.getFullYear() !== new Date().getFullYear() && { year: "numeric" }),
      }))
    : date.toLocaleString(preferences.language, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  return <time dateTime={valueText} data-no-i18n>{label}</time>;
}

function WorkActivityDetail({ selected, epoch, continueFrom }: {
  selected: ActivitySelection; epoch: string; continueFrom?: (goal: string, source: RecordValue) => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const id = selected.id, goal = selected.goal;
  const options = { path: { task_id: id }, query: { objective_id: goal } };
  const task = useQuery("getHyperTask", options);
  const row = task.row;
  const linked = task.loaded && !task.error && !!row.session_id && !!row.workspace_id;
  const receipts = useTranscriptHistory("listHyperTaskInstructions", {
    path: options.path, query: { objective_id: goal, limit: 20 },
  }, linked, epoch);
  const execution = record(row.execution);
  const delivery = record(execution.delivery);
  const source = { kind: "message", id: delivery.message_id, version: delivery.message_version,
    digest: delivery.message_digest, session_id: row.session_id, workspace_id: row.workspace_id,
    run_id: row.run_id, generation: execution.generation, workspace_name: row.workspace_name, task_id: id };
  const reports = useQuery("listHyperTaskReports", options, linked);
  const result = reports.rows.find(report => report.kind === "result" && report.task_id === id &&
    report.session_id === row.session_id && report.run_id === row.run_id && report.generation === execution.generation);
  const activity = text(row.activity || row.state);
  const appearance = activityAppearance(activity);
  const [technical, setTechnical] = useState(false);
  const [extra, setExtra] = useState(false);
  if (task.error) return <div className="hyper-activity-error" role="alert">
    <span>{task.error.message}</span><Button onClick={() => void task.reload()}>{t("Retry")}</Button>
  </div>;
  if (!task.loaded || row.id !== id || row.objective_id !== goal) return <p role="status">{t("Loading…")}</p>;
  const instructions = [...receipts.rows].reverse();
  return <>
    <header className="hyper-activity-task-heading">
      <div className="hyper-activity-icon" data-tone={appearance.tone}><Glyph name={appearance.icon} size={19} /></div>
      <div>
        <h3 tabIndex={-1} data-no-i18n>{text(row.outcome) || selected.title}</h3>
        <p><span data-no-i18n>{text(row.workspace_name)}</span>{" · "}
          <span data-tone={appearance.tone}>{t(activityLabels[activity] || "Source unavailable")}</span></p>
      </div>
    </header>
    {linked && <button type="button" className="text-button hyper-activity-session"
      onClick={() => openNoticeWorkspace(client, source.id && source.digest ? source : { ...source, kind: "session" })}>
      <Glyph name="chat" size={15} />{t("Open workspace conversation")}<Glyph name="right" size={13} />
    </button>}
    <ol className="hyper-activity-timeline">
      <li>
        <span className="hyper-activity-step-icon"><Glyph name="branch" size={14} /></span>
        <section>
          <h4>{t("HyperAgent instruction")}</h4>
          {instructions.length > 0 ? instructions.map(receipt => <div className="hyper-activity-step-body" key={text(receipt.id)}>
            <WorkspaceInstruction value={text(receipt.text)} />
            <ActivityDate value={receipt.delivered_at} />
          </div>) : <div className="hyper-activity-step-body">
            <WorkspaceInstruction value={text(row.outcome)} />
            {!linked && <span>{t("Awaiting delivery to the workspace")}</span>}
            <ActivityDate value={row.created_at} />
          </div>}
          {receipts.error && <p role="status">{receipts.error.message}</p>}
          {receipts.hasOlder && <Button type="button" disabled={receipts.loadingOlder}
            onClick={() => void receipts.loadOlder()}>{t("Load earlier instructions")}</Button>}
        </section>
      </li>
      <li>
        <span className="hyper-activity-step-icon" data-tone={appearance.tone}>
          <Glyph name={source.id || result ? "check" : appearance.icon} size={14} />
        </span>
        <section>
          <h4>{t("WorkspaceAgent conclusion")}</h4>
          {source.id || result ? <div className="hyper-activity-step-body">
            <WorkspaceReplyContent source={source} fallback={text(result?.summary)} />
            <ActivityDate value={result?.created_at} />
            {continueFrom && Boolean(source.id && source.digest && source.version && source.generation) &&
              <button className="text-button" type="button" onClick={() => continueFrom(goal, source)}>
                <Glyph name="chat" size={13} />{t("Continue from this result")}
              </button>}
          </div> : <p>{t(appearance.busy || !linked ? "Waiting for a workspace reply" : "No conclusion was published.")}</p>}
        </section>
      </li>
    </ol>
    {(records(execution.questions).length > 0 || records(execution.approvals).length > 0 ||
      execution.has_unknown_operations === true) && <WorkspaceExecution task={row} />}
    {row.management_state && <details className="hyper-activity-tools" onToggle={event => setTechnical(event.currentTarget.open)}>
      <summary>{t("Execution settings and controls")}</summary>
      {technical && <TaskControls task={row} />}
    </details>}
    <details className="hyper-activity-tools" onToggle={event => setExtra(event.currentTarget.open)}>
      <summary>{t("Evidence and dependencies")}</summary>
      {extra && <TaskDetail row={row} goal={goal} focused />}
    </details>
  </>;
}

function TargetActivity({ selected, epoch, enabled, openTask }: {
  selected: ActivitySelection; epoch: string; enabled: boolean; openTask: (value: ActivitySelection) => void;
}) {
  const { api } = useClient();
  const t = useTranslation();
  const objective = useQuery("getHyperObjective", { path: { objective_id: selected.goal }, query: { plan_view: "summary" } });
  const revision = number(record(objective.row.planning).input_revision, number(objective.row.input_revision));
  const rows = useQuery("listHyperTargetResolutions", {
    path: { objective_id: selected.goal }, query: { input_revision: revision, resolution_id: selected.id, limit: 20 },
  }, revision > 0);
  const row = rows.rows.find(item => item.id === selected.id);
  const [choice, setChoice] = useState<WorkspaceReply>();
  const [reference, setReference] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const request = useRef({ fingerprint: "", key: "" });
  const canChoose = enabled && objective.row.intent === "active" && !objective.row.review_required;
  async function submit(recipient: WorkspaceReply, value: string) {
    if (busy || !canChoose || !value.trim()) return;
    if (row?.id !== recipient.id || row.version !== recipient.version) {
      setError("The workspace choices changed while you were typing. Choose a current question or send a new instruction.");
      return;
    }
    const fingerprint = JSON.stringify([recipient, value]);
    if (request.current.fingerprint !== fingerprint) request.current = { fingerprint, key: crypto.randomUUID() };
    setBusy(true);
    setError("");
    try {
      const accepted = await resolveWorkspaceChoice(api, selected.goal, epoch, recipient, value, request.current.key);
      setChoice(undefined);
      setReference("");
      request.current = { fingerprint: "", key: "" };
      if (accepted.state === "registered" && accepted.work_item_id) openTask({
        kind: "task", id: text(accepted.work_item_id), goal: selected.goal, title: text(accepted.outcome) || selected.title,
      });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (row?.state === "registered" && row.work_item_id) openTask({
      kind: "task", id: text(row.work_item_id), goal: selected.goal, title: text(row.outcome),
    });
  }, [row, openTask, selected.goal]);
  if (objective.error || rows.error) return <p role="alert">{objective.error?.message || rows.error?.message}</p>;
  if (!row) return <p role="status">{t(rows.loaded ? "This workspace choice is no longer available." : "Loading…")}</p>;
  return <>
    <WorkspaceTargets rows={[row]} enabled={canChoose && !busy} adoptionScope={{ objective: selected.goal, epoch }}
      choose={value => { setChoice(value); setReference(""); setError(""); }}
      confirm={(value, workspace) => void submit(value, workspace)} />
    {choice && <form className="hyper-activity-target-form" onSubmit={event => {
      event.preventDefault();
      void submit(choice, reference);
    }}>
      <label>{t(choice.action === "answer" ? "Candidate number, name or path" : "Workspace name, ID or full path")}
        <input autoFocus value={reference} disabled={busy} onChange={event => setReference(event.target.value)} />
      </label>
      <div>
        <Button type="submit" primary disabled={!canChoose || busy || !reference.trim()}>{t("Confirm workspace")}</Button>
        <Button type="button" disabled={busy} onClick={() => setChoice(undefined)}>{t("Cancel")}</Button>
      </div>
    </form>}
    {error && <p role="alert">{t(error)}</p>}
  </>;
}

export function WorkspaceActivity({ conversation, objective, epoch, enabled, selected, select, controls, continueFrom }: {
  conversation: string; objective: string; epoch: string; enabled: boolean;
  selected: ActivitySelection | null; select: (value: ActivitySelection | null) => void; controls?: ReactNode;
  continueFrom?: (goal: string, source: RecordValue) => void;
}) {
  const t = useTranslation();
  const scope = conversation ? { conversation_id: conversation } : { objective_id: objective };
  const tasks = useTranscriptHistory("listHyperTasks", { query: { ...scope, limit: 30 } }, !!(conversation || objective), epoch);
  const pending = useQuery("listHyperNotifications", { query: { ...scope, pending_only: true, limit: 50 } },
    !!(conversation || objective));
  const detail = useQuery("getHyperObjective", { path: { objective_id: objective }, query: { plan_view: "summary" } },
    !!objective);
  const revision = number(record(detail.row.planning).input_revision, number(detail.row.input_revision));
  const targets = useQuery("listHyperTargetResolutions", {
    path: { objective_id: objective }, query: { input_revision: revision, limit: 20 },
  }, !!revision && record(detail.row.planning).status === "proposed");
  const choices = new Map<string, ActivitySelection>();
  for (const item of pending.rows) {
    const source = record(item.source);
    if (source.kind === "target" && source.id && item.objective_id) choices.set(text(source.id), {
      kind: "target", id: text(source.id), goal: text(item.objective_id), title: text(source.label || item.objective_title),
    });
  }
  for (const row of targets.rows) {
    if (row.state !== "registered" || row.existing_task_required) choices.set(text(row.id), {
      kind: "target", id: text(row.id), goal: objective, title: text(row.outcome),
    });
  }
  const [needsInput, setNeedsInput] = useState(false);
  const rows = needsInput ? tasks.rows.filter(row => {
    const tone = activityAppearance(text(row.activity || row.state)).tone;
    return tone === "attention" || tone === "error";
  }) : tasks.rows;
  const detailTitle = useRef<HTMLHeadingElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const listPosition = useRef<{ top: number; id: string } | undefined>(undefined);
  const [management, setManagement] = useState(false);
  function open(value: ActivitySelection) {
    if (scroll.current) listPosition.current = { top: scroll.current.scrollTop, id: value.id };
    select(value);
  }
  useLayoutEffect(() => {
    if (selected) detailTitle.current?.focus({ preventScroll: true });
    else if (listPosition.current && scroll.current) {
      const { top, id } = listPosition.current;
      scroll.current.scrollTop = top;
      Array.from(scroll.current.querySelectorAll<HTMLButtonElement>("[data-activity-id]"))
        .find(button => button.dataset.activityId === id)?.focus({ preventScroll: true });
      listPosition.current = undefined;
    }
  }, [selected]);
  let lastDay = "";
  return <Localized><section className="hyper-activity-panel" role="complementary" aria-label={t("Activity")}>
    <header className="hyper-activity-header">
      {selected && <IconButton icon="back" label="Back to activity" onClick={() => select(null)} />}
      {!selected && <Glyph name="activity" size={17} className="hyper-activity-emblem" />}
      <h2 ref={detailTitle} tabIndex={-1}>{t(selected ? "Task details" : "Activity")}</h2>
      {!selected && <button type="button" className="hyper-activity-filter" aria-pressed={needsInput}
        onClick={() => setNeedsInput(!needsInput)}>{t("Needs input")}</button>}
    </header>
    <div ref={scroll} className="hyper-activity-scroll" key={selected ? `${selected.kind}:${selected.id}` : "activity"}>
      {selected ? (selected.kind === "task"
        ? <WorkActivityDetail selected={selected} epoch={epoch} continueFrom={enabled ? continueFrom : undefined} />
        : <TargetActivity selected={selected} epoch={epoch} enabled={enabled} openTask={select} />) : <>
        {!!choices.size && <section className="hyper-activity-group" aria-label={t("Needs input")}>
          {[...choices.values()].map(choice => <button type="button" className="hyper-activity-row"
            key={choice.id} data-activity-id={choice.id} title={choice.title} onClick={() => open(choice)}>
            <span><strong data-no-i18n>{choice.title}</strong><small data-tone="attention">{t("Choose a workspace")}</small></span>
            <span className="hyper-activity-icon" data-tone="attention"><Glyph name="folder" size={18} /></span>
          </button>)}
        </section>}
        {tasks.error && <p role="alert">{tasks.error.message} <Button onClick={() => void tasks.reload()}>{t("Retry")}</Button></p>}
        {tasks.loading && <p role="status">{t("Loading…")}</p>}
        {rows.map(row => {
          const id = text(row.id), goal = text(row.objective_id), title = text(row.outcome),
            status = text(row.activity || row.state), appearance = activityAppearance(status);
          const day = new Date(text(row.created_at)).toDateString();
          const showDay = day !== "Invalid Date" && day !== lastDay;
          lastDay = day;
          return <div key={id} className="hyper-activity-item">
            {showDay && <h3><ActivityDate value={row.created_at} day /></h3>}
            <button type="button" className="hyper-activity-row" data-activity-id={id} title={title}
              onClick={() => open({ kind: "task", id, goal, title })}>
              <span><strong data-no-i18n>{title}</strong>
                <small><span data-tone={appearance.tone}>{t(activityLabels[status] || "Source unavailable")}</span>
                  {!!row.workspace_name && <span data-no-i18n>{" · "}{text(row.workspace_name)}</span>}</small>
              </span>
              <span className="hyper-activity-icon" data-tone={appearance.tone}>
                <Glyph name={appearance.icon} size={18} className={appearance.busy ? "hyper-spinning" : undefined} />
              </span>
            </button>
          </div>;
        })}
        {!tasks.loading && !tasks.error && !tasks.hasOlder && !rows.length && !choices.size &&
          <p className="hyper-activity-empty">
          {t(needsInput ? "Nothing needs your input." : "No workspace activity yet.")}
        </p>}
        {tasks.hasOlder && <Button type="button" disabled={tasks.loadingOlder} onClick={() => void tasks.loadOlder()}>
          {t(tasks.loadingOlder ? "Loading…" : "Load more activity")}
        </Button>}
        {tasks.olderError && <p role="alert">{tasks.olderError}</p>}
        {controls && <details className="hyper-activity-tools" open={management}
          onToggle={event => setManagement(event.currentTarget.open)}>
          <summary>{t("Manage objective")}</summary>{management && controls}
        </details>}
      </>}
    </div>
  </section></Localized>;
}
