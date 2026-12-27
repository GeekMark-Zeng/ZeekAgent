import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { MarkdownMessage } from "../../MarkdownMessage";
import { usePreferences } from "../../preferences";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { Button, Glyph, IconButton } from "../../../../../packages/design-system/ui";
import { AssignmentDetails, instructionHeading, WorkspaceInstruction } from "../shared/WorkspaceInstruction";
import { resolveWorkspaceChoice, WorkspaceTargets, type WorkspaceReply } from "./WorkspaceTargets";
import { WorkspaceExecution } from "./WorkspaceExecution";
import { objectiveStatus } from "./objective-status";
import { workspaceReplyProse } from "./WorkspaceReplyContent";
import { briefWorkspaceSummary } from "./WorkspaceSummary";
import { TaskControls } from "./TaskControls";
import { TaskDetail } from "./WorkItemQueue";
import { useTaskDetail } from "./use-task-detail";
import { QueryError } from "./QueryError";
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

function TaskDetailDisclosure({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return <details className="hyper-task-disclosure" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>
      {label}
    </summary>
    {open && <div className="hyper-task-disclosure-body">{children}</div>}
  </details>;
}

function TaskReplyEntry({ reply, current, continueFrom }: {
  reply: RecordValue; current: RecordValue; continueFrom?: (source: RecordValue) => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const source = { ...current, id: reply.message_id, version: reply.message_version, digest: reply.message_digest,
    run_id: reply.run_id, generation: reply.generation };
  const canContinue = source.id === current.id && source.version === current.version && source.digest === current.digest &&
    source.run_id === current.run_id && source.generation === current.generation;
  const summary = briefWorkspaceSummary(workspaceReplyProse(reply.summary) || workspaceReplyProse(reply.excerpt));
  return <li data-author="workspace">
    <span className="hyper-task-marker"><Glyph name="chat" size={15} /></span>
    <header className="hyper-task-timeline-heading">
      <strong>{t("Workspace Agent reply summary")}</strong>
      <ActivityDate value={reply.replied_at} />
    </header>
    <div className="hyper-task-timeline-reply">
      {summary ? <MarkdownMessage text={summary} /> : <p>{t("No reply summary is available.")}</p>}
      <footer>
        <button type="button" className="text-button hyper-activity-link" onClick={() => openNoticeWorkspace(client, source)}>
          <span>{t("Open original reply")}</span><Glyph name="right" size={13} />
        </button>
        {continueFrom && canContinue &&
          <button type="button" className="text-button hyper-activity-link" onClick={() => continueFrom(source)}>
            <Glyph name="chat" size={14} /><span>{t("Continue from this result")}</span>
          </button>}
      </footer>
    </div>
  </li>;
}

function WorkActivityDetail({ selected, epoch, continueFrom }: {
  selected: ActivitySelection; epoch: string; continueFrom?: (goal: string, source: RecordValue) => void;
}) {
  const t = useTranslation();
  const client = useClient();
  const id = selected.id, goal = selected.goal;
  const task = useTaskDetail(selected);
  const row = task.row;
  const linked = task.loaded && !task.problem && !!row.session_id && !!row.workspace_id;
  const receipts = useTranscriptHistory("listHyperTaskInstructions", {
    path: task.path, query: { objective_id: goal, limit: 20, include_replies: true },
  }, linked, epoch);
  const execution = record(row.execution);
  const delivery = record(execution.delivery);
  const source = { kind: "message", id: delivery.message_id, version: delivery.message_version,
    digest: delivery.message_digest, session_id: row.session_id, workspace_id: row.workspace_id,
    run_id: row.run_id, generation: execution.generation, workspace_name: row.workspace_name, task_id: id };
  const activity = text(row.activity || row.state);
  const appearance = activityAppearance(activity);
  if (task.problem) return <QueryError message={task.problem} retry={task.reload} />;
  if (!task.loaded) return <header className="hyper-activity-task-heading" aria-busy="true">
    <span className="hyper-activity-task-state" role="status">
      <Glyph name="clock" size={14} />{t("Loading…")}
    </span>
    {selected.title && <h3 data-no-i18n>{selected.title}</h3>}
  </header>;
  const instructions = [...receipts.rows].reverse();
  const title = text(row.outcome) || selected.title;
  const titleInFirstInstruction = !receipts.hasOlder && !instructions[0]?.source_excerpt &&
    instructionHeading(text(instructions[0]?.text)) === title.trim();
  const lastInstructionByTurn = new Map(instructions.map(receipt => [receipt.turn_id, receipt.id]));
  const continueWithReply = continueFrom ? (reply: RecordValue) => continueFrom(goal, reply) : undefined;
  return <div className="hyper-activity-detail">
    <header className="hyper-activity-task-heading">
      <div className="hyper-activity-task-meta">
        {Boolean(row.workspace_name) && <span className="hyper-activity-workspace" data-no-i18n>
          <Glyph name="folder" size={15} />{text(row.workspace_name)}
        </span>}
        <span className="hyper-activity-task-state" data-tone={appearance.tone}>
          <Glyph name={appearance.icon} size={14} className={appearance.busy ? "hyper-spinning" : undefined} />
          {t(activityLabels[activity] || "Source unavailable")}
        </span>
      </div>
      {!titleInFirstInstruction && <h3 data-no-i18n>{title}</h3>}
      {linked && <button type="button" className="text-button hyper-activity-link"
        onClick={() => openNoticeWorkspace(client, source.id && source.digest ? source : { ...source, kind: "session" })}>
        <Glyph name="chat" size={15} /><span>{t("Open workspace conversation")}</span><Glyph name="right" size={13} />
      </button>}
    </header>
    {(records(execution.questions).length > 0 || records(execution.approvals).length > 0 ||
      execution.has_unknown_operations === true) && <WorkspaceExecution task={row} />}
    {receipts.hasOlder && <Button type="button" className="hyper-task-load-earlier" disabled={receipts.loadingOlder}
      onClick={() => void receipts.loadOlder()}>{t("Load earlier instructions")}</Button>}
    {receipts.olderError && <p className="hyper-activity-empty" role="alert">{receipts.olderError}</p>}
    {instructions.length > 0 && <ol className="hyper-task-timeline" aria-label={t("Assignment timeline")}>
      {instructions.map(receipt => {
        const reply = record(receipt.reply);
        const excerpt = text(receipt.source_excerpt);
        return <Fragment key={text(receipt.id)}>
          <li>
            <span className="hyper-task-marker"><Glyph name="hyperAgent" size={15} /></span>
            <header className="hyper-task-timeline-heading">
              <strong>{t("HyperAgent instruction")}</strong>
              <ActivityDate value={receipt.delivered_at} />
            </header>
            {excerpt ? <div className="workspace-instruction">
              <MarkdownMessage text={excerpt} />
              <AssignmentDetails value={text(receipt.text)} />
            </div> : <WorkspaceInstruction value={text(receipt.text)} />}
          </li>
          {lastInstructionByTurn.get(receipt.turn_id) === receipt.id && Boolean(reply.message_id) &&
            <TaskReplyEntry reply={reply} current={source} continueFrom={continueWithReply} />}
        </Fragment>;
      })}
    </ol>}
    {receipts.loading && !instructions.length && <p className="hyper-activity-empty" role="status">{t("Loading…")}</p>}
    {receipts.error && <div className="hyper-activity-error" role="alert">
      <span>{receipts.error.message}</span><Button type="button" onClick={() => void receipts.reload()}>{t("Retry")}</Button>
    </div>}
    {!receipts.loading && !receipts.error && !instructions.length && <p className="hyper-activity-empty">{
      t(linked ? "No received instructions are available." : "Awaiting delivery to the workspace")
    }</p>}
    {appearance.busy && instructions.length > 0 && !record(instructions.at(-1)?.reply).message_id &&
      <p className="hyper-activity-empty" role="status">{t("Waiting for a workspace reply")}</p>}
    <div className="hyper-activity-secondary">
      {Boolean(row.management_state) && <TaskDetailDisclosure label={t("Execution settings and controls")}>
        <TaskControls task={row} />
      </TaskDetailDisclosure>}
      <TaskDetailDisclosure label={t("Evidence and dependencies")}>
        <TaskDetail row={row} goal={goal} focused />
      </TaskDetailDisclosure>
    </div>
  </div>;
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
  const [needsInput, setNeedsInput] = useState(false);
  const tasks = useTranscriptHistory("listHyperTasks", {
    query: { ...scope, limit: 30, ...(needsInput && { needs_input: true }) },
  }, !!(conversation || objective), epoch);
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
  // Older remote services may ignore the optional filter.
  const rows = needsInput ? tasks.rows.filter(row => {
    const tone = activityAppearance(text(row.activity || row.state)).tone;
    return tone === "attention" || tone === "error";
  }) : tasks.rows;
  const detailTitle = useRef<HTMLHeadingElement>(null);
  const scroll = useRef<HTMLDivElement>(null);
  const listPosition = useRef<{ top: number; id: string } | undefined>(undefined);
  const [disclosure, setDisclosure] = useState<{ scope: string; open: boolean }>();
  const controlScope = JSON.stringify([objective, detail.row.restore_id]);
  const management = disclosure?.scope === controlScope ? disclosure.open :
    !!detail.row.directory_status || !!detail.row.review_required;
  const status = objectiveStatus(detail.row, "detail");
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
  return <section className="hyper-activity-panel" role="complementary" aria-label={t("Activity")}>
    <header className="hyper-activity-header">
      {selected && <IconButton icon="back" label="Back to activity" onClick={() => select(null)} />}
      {!selected && <Glyph name="activity" size={17} className="hyper-activity-emblem" />}
      <h2 ref={detailTitle} tabIndex={-1}>{t(selected ? "Task details" : "Activity")}</h2>
      {!selected && <button type="button" className="hyper-activity-filter" aria-pressed={needsInput}
        onClick={() => setNeedsInput(!needsInput)}>
        <Glyph name={needsInput ? "check" : "priority"} size={14} />{t("Needs input")}
      </button>}
    </header>
    <div ref={scroll} className="hyper-activity-scroll"
      key={selected ? `${selected.kind}:${selected.id}` : needsInput ? "pending" : "activity"}>
      {selected ? (selected.kind === "task"
        ? <WorkActivityDetail selected={selected} epoch={epoch} continueFrom={enabled ? continueFrom : undefined} />
        : <TargetActivity selected={selected} epoch={epoch} enabled={enabled} openTask={select} />) : <>
        {!!choices.size && <section className="hyper-activity-group" aria-label={t("Needs input")}>
          {[...choices.values()].map(choice => <button type="button" className="hyper-activity-row"
            key={choice.id} data-activity-id={choice.id} data-tooltip={choice.title} onClick={() => open(choice)}>
            <span><strong data-no-i18n>{choice.title}</strong><small data-tone="attention">{t("Choose a workspace")}</small></span>
            <span className="hyper-activity-icon" data-tone="attention"><Glyph name="folder" size={18} /></span>
          </button>)}
        </section>}
        {tasks.error && <QueryError message={tasks.error.message} retry={tasks.reload} />}
        {tasks.loading && <p role="status">{t("Loading…")}</p>}
        {rows.map(row => {
          const id = text(row.id), goal = text(row.objective_id), title = text(row.outcome),
            status = text(row.activity || row.state), appearance = activityAppearance(status);
          const day = new Date(text(row.created_at)).toDateString();
          const showDay = day !== "Invalid Date" && day !== lastDay;
          lastDay = day;
          return <div key={id} className="hyper-activity-item">
            {showDay && <h3><ActivityDate value={row.created_at} day /></h3>}
            <button type="button" className="hyper-activity-row" data-activity-id={id} data-tooltip={title}
              onClick={() => open({ kind: "task", id, goal, title })}>
              <span className="hyper-activity-icon" data-tone={appearance.tone}>
                <Glyph name={appearance.icon} size={18} className={appearance.busy ? "hyper-spinning" : undefined} />
              </span>
              <span className="hyper-activity-description">
                <strong data-no-i18n>{title}</strong>
                <small>
                  {!!row.workspace_name && <span data-no-i18n>{text(row.workspace_name)}</span>}
                  <span data-tone={appearance.tone}>{t(activityLabels[status] || "Source unavailable")}</span>
                </small>
              </span>
            </button>
          </div>;
        })}
        {!tasks.loading && !tasks.error && !tasks.hasOlder && !rows.length && !choices.size &&
          <p className="hyper-activity-placeholder">
            <Glyph name={needsInput ? "check" : "checklist"} size={28} aria-hidden="true" />
            {t(needsInput ? "Nothing needs your input." : "No workspace activity yet.")}
          </p>}
        {tasks.hasOlder && <Button type="button" disabled={tasks.loadingOlder} onClick={() => void tasks.loadOlder()}>
          {t(tasks.loadingOlder ? "Loading…" : "Load more activity")}
        </Button>}
        {tasks.olderError && <p role="alert">{t(tasks.olderError)}</p>}
        {controls && <details key={controlScope} className="hyper-activity-tools" open={management}
          onToggle={event => setDisclosure({ scope: controlScope, open: event.currentTarget.open })}>
          <summary>
            {t("Manage objective")}
            {!management && status.tone === "attention" && <small>
              <Glyph name={status.icon} size={13} />
              {t(status.label).replace("{count}", String(number(detail.row.unassigned_required)))}
            </small>}
          </summary>
          {management && controls}
        </details>}
      </>}
    </div>
  </section>;
}
