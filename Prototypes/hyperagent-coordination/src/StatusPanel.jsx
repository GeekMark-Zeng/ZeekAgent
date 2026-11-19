import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowSquareOut,
  BellRinging,
  BookOpen,
  CaretDown,
  CaretLeft,
  CaretRight,
  ChartBar,
  CheckCircle,
  CircleNotch,
  Clock,
  Cube,
  Desktop,
  DeviceMobile,
  FastForward,
  FlowArrow,
  GitBranch,
  HourglassMedium,
  Pause,
  PlugsConnected,
  Pulse,
  Receipt,
  ShieldCheck,
  ShoppingCartSimple,
  SlidersHorizontal,
  Flag,
  WarningCircle,
  X,
} from "@phosphor-icons/react";
import { copy, workspace } from "./content.js";
import { CAPACITY, counts } from "./coordination.mjs";
import { workspaceNames } from "./CoordinationReply.jsx";

const workspaceIcons = {
  gateway: PlugsConnected,
  merchant: Desktop,
  payments: Receipt,
  orders: ShoppingCartSimple,
  reports: ChartBar,
  audit: ShieldCheck,
  mobile: DeviceMobile,
  docs: BookOpen,
  joint: GitBranch,
  monitor: Pulse,
};
const statusIcons = {
  running: CircleNotch,
  approval: ShieldCheck,
  queued: Clock,
  dependency: GitBranch,
  blocked: WarningCircle,
  done: CheckCircle,
};
const reasons = {
  running: "activeDetail",
  approval: "waitingDetail",
  queued: "queueDetail",
  dependency: "dependencyDetail",
  blocked: "blockedDetail",
  done: "completedDetail",
};
const groups = [
  ["attentionGroup", ["approval", "blocked"]],
  ["workGroup", ["running"]],
  ["waitGroup", ["queued", "dependency"]],
  ["doneGroup", ["done"]],
];

export function StatusMark({ status, resume = false }) {
  const Icon = statusIcons[status];
  return (
    <span className={`status-mark ${status}`}>
      <Icon size={14} weight="bold" className={status === "running" ? "spinning" : ""} />
      {status === "queued" && resume ? copy.approvedQueue : copy[status]}
    </span>
  );
}

function ReceiptDetails({ task, onReview, onSession }) {
  const received = task.resume || !["queued", "dependency"].includes(task.status);
  return (
    <div className="receipt-details" id={`details-${task.id}`}>
      <div className="receipt-meta">
        <FlowArrow size={14} />
        <span>{received ? copy.received : copy.notDispatched}</span>
        <span className="dash" />
        {copy.agentName}
      </div>
      <p>{task.original || workspace(task.id)[2]}</p>
      {task.custom && task.custom !== task.original && (
        <p>
          <span className="meta">{copy.draft} · </span>
          {task.custom}
        </p>
      )}
      <div className="reason">{copy[reasons[task.status]]}</div>
      <dl className="execution-facts">
        {task.currentModel && (
          <>
            <dt>{copy.workerModel}</dt>
            <dd>{copy.models.bindings[task.currentModel].name}</dd>
          </>
        )}
        {(!task.currentModel || task.nextModel) && (
          <>
            <dt>{copy.nextModel}</dt>
            <dd>{copy.models.bindings[task.nextModel ?? copy.models.workerDefault].name}</dd>
          </>
        )}
        <dt>{copy.workerPermission}</dt>
        <dd>{copy[task.permission]}</dd>
      </dl>
      <div className="row-links">
        {task.status === "approval" && (
          <button className="inline amber" onClick={() => onReview(task.id)}>
            {copy.reviewAction}
            <ArrowRight />
          </button>
        )}
        {received && (
          <button className="inline" onClick={() => onSession(task.id)}>
            {copy.rawSession}
            <ArrowSquareOut />
          </button>
        )}
      </div>
    </div>
  );
}

function WorkspaceRow({ task, selected, onSelect, ...actions }) {
  const Icon = workspaceIcons[task.id] ?? Cube;
  return (
    <article className={`workspace-row ${selected ? "expanded" : ""}`}>
      <button
        className="row-head"
        aria-expanded={selected}
        aria-controls={`details-${task.id}`}
        onClick={() => onSelect(selected ? null : task.id)}
      >
        <span className={`workspace-icon ${task.status}`}>
          <Icon size={19} />
        </span>
        <span className="row-name">
          <strong>{workspace(task.id)[0]}</strong>
          <small>{task.original || workspace(task.id)[1]}</small>
        </span>
        <StatusMark status={task.status} resume={task.resume} />
        <CaretRight size={12} className="row-caret" weight="bold" />
      </button>
      {selected && <ReceiptDetails task={task} {...actions} />}
    </article>
  );
}

export function eventText(message) {
  const name = message.taskId ? workspace(message.taskId)[0] : "";
  if (message.kind === "attention") return `${name} · ${copy.initialAsk}`;
  if (message.kind === "milestone") return `${name} ${copy.finishedText}`;
  if (message.kind === "dispatch")
    return `${message.started.map((id) => workspace(id)[0]).join(", ")} ${copy.startedText}`;
  if (message.kind === "decision")
    return `${name} · ${copy[message.allow ? "approvalAllowed" : "approvalDenied"]}`;
  if (message.kind === "plan") return copy.initialAssign;
  if (message.kind === "sent" || message.kind === "executionSettings")
    return `${workspaceNames(message.ids)} · ${message.kind === "sent" ? copy.routedActivity : copy.workerSettings}`;
  if (message.kind === "clarification") return copy.needsClarification;
  if (message.kind === "status") return copy.statusSummary;
  return copy[message.key] ?? message.text ?? "";
}

export function StatusPanel({
  goal,
  selected,
  onSelect,
  onReview,
  onSession,
  onClose,
  onAdvance,
  globalRunning,
  modalDrawer,
  closeButton,
  focusRequest,
}) {
  const [tab, setTab] = useState("tasks");
  const [filter, setFilter] = useState("all");
  const [closedGroups, setClosedGroups] = useState(new Set(["doneGroup"]));
  const scrollArea = useRef(null);
  const summary = counts(goal.tasks);
  const events = goal.messages.filter((message) => message.kind !== "user");
  useEffect(() => {
    if (!focusRequest) return;
    setTab("tasks");
    setFilter("all");
    setClosedGroups(new Set(focusRequest.id ? [] : ["doneGroup"]));
    const frame = requestAnimationFrame(() => {
      if (focusRequest.id)
        document.querySelector(`#details-${focusRequest.id}`)?.scrollIntoView({ block: "nearest" });
      else scrollArea.current?.scrollTo({ top: 0 });
    });
    return () => cancelAnimationFrame(frame);
  }, [focusRequest]);
  function fold(key) {
    setClosedGroups((old) => {
      const next = new Set(old);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }
  return (
    <aside
      className="status-panel"
      id="workspace-status"
      aria-label={copy.statusTitle}
      role={modalDrawer ? "dialog" : undefined}
      aria-modal={modalDrawer || undefined}
    >
      <header className="side-header">
        <div>
          <div className="kicker">
            <Flag weight="bold" size={15} />
            {copy.objective}
          </div>
          <h2>{copy.statusTitle}</h2>
        </div>
        <button ref={closeButton} className="icon-btn mobile-only" onClick={onClose} aria-label={copy.close}>
          <X />
        </button>
      </header>
      <div className="summary-line">
        <span>
          {goal.tasks.length} {copy.workspaceCount}
        </span>
        <i />
        <span>
          {summary.done} {copy.completedCount}
        </span>
        {goal.paused && (
          <span className="paused-indicator">
            <Pause />
            {copy.paused}
          </span>
        )}
      </div>
      <div className="capacity" title={copy.capacityHint}>
        <span>{copy.capacity}</span>
        <div className="capacity-meter" aria-hidden="true">
          {Array.from({ length: CAPACITY }, (_, i) => (
            <b key={i} className={i < globalRunning ? "occupied" : ""} />
          ))}
        </div>
        <strong>
          {globalRunning}
          <em> / {CAPACITY}</em>
        </strong>
      </div>
      <div className="panel-bar">
        <div className="panel-tabs" role="group" aria-label={copy.statusTitle}>
          {["tasks", "activity"].map((key) => (
            <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>
              {copy[key]}
              {key === "tasks" && <small>{goal.tasks.length}</small>}
            </button>
          ))}
        </div>
        {tab === "tasks" && (
          <label className="filter-pick" title={copy.filterLabel}>
            <SlidersHorizontal size={15} />
            <span>{filter === "all" ? copy.filterLabel : copy[filter]}</span>
            <CaretDown size={9} />
            <select
              aria-label={copy.filterLabel}
              value={filter}
              onChange={(event) => {
                setFilter(event.target.value);
                setClosedGroups(new Set());
              }}
            >
              {["all", ...Object.keys(statusIcons)].map((key) => (
                <option key={key} value={key}>
                  {copy[key]}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <div className="panel-list" ref={scrollArea}>
        {tab === "tasks" ? (
          <>
            {groups.map(([key, states]) => {
              const tasks = goal.tasks.filter(
                (task) => states.includes(task.status) && (filter === "all" || task.status === filter),
              );
              if (!tasks.length) return null;
              const closed = closedGroups.has(key);
              return (
                <section className={`task-group ${key}`} key={key}>
                  <button className="group-head" aria-expanded={!closed} onClick={() => fold(key)}>
                    {key === "attentionGroup" && <BellRinging size={14} weight="bold" />}
                    <span>{copy[key]}</span>
                    <small>{tasks.length}</small>
                    <CaretDown size={12} className={closed ? "folded" : ""} />
                  </button>
                  {!closed &&
                    tasks.map((task) => (
                      <WorkspaceRow
                        key={task.id}
                        task={task}
                        selected={selected === task.id}
                        onSelect={onSelect}
                        onReview={onReview}
                        onSession={onSession}
                      />
                    ))}
                </section>
              );
            })}
            {(!goal.tasks.length || (filter !== "all" && !summary[filter])) && (
              <div className="empty-side">
                <HourglassMedium size={27} />
                <strong>
                  {goal.tasks.length
                    ? copy.nothing
                    : goal.pendingInput
                      ? copy[goal.pendingInput.reason === "target" ? "needsClarification" : "waitingModel"]
                      : copy.emptyTasks}
                </strong>
                <p>
                  {goal.tasks.length
                    ? copy.nothingNote
                    : goal.pendingInput
                      ? copy.noDispatch
                      : copy.emptyTasksNote}
                </p>
                {goal.tasks.length > 0 && (
                  <button className="inline" onClick={() => setFilter("all")}>
                    {copy.clearFilter}
                  </button>
                )}
              </div>
            )}
          </>
        ) : (
          <div className="activities">
            {events.length ? (
              events
                .slice()
                .reverse()
                .map((event) => (
                  <div className="activity" key={event.id}>
                    <span className="activity-marker" />
                    <time>{event.time}</time>
                    <p>{eventText(event)}</p>
                  </div>
                ))
            ) : (
              <p>{copy.activityEmpty}</p>
            )}
          </div>
        )}
      </div>
      <footer className="sim-controls">
        <span className="demo-label" title={copy.onlyDemo}>
          <i />
          {copy.simulation}
        </span>
        <button className="step-btn" title={copy.advanceDescription} onClick={onAdvance} disabled={!globalRunning}>
          <FastForward size={16} />
          {copy.advance}
        </button>
      </footer>
    </aside>
  );
}

export function SessionPeek({ task, onBack }) {
  return (
    <>
      <button className="inline subdued" onClick={onBack}>
        <CaretLeft />
        {copy.back}
      </button>
      <div className="modal-workspace">
        <span className="workspace-icon">
          <Cube size={22} />
        </span>
        <div>
          <span className="meta">{copy.sessionPreview}</span>
          <h2>{workspace(task.id)[0]}</h2>
        </div>
      </div>
      <section className="session-quote">
        <span className="meta">{copy.from}</span>
        <p>{task.original || workspace(task.id)[2]}</p>
        {task.custom && task.custom !== task.original && (
          <p>
            <span className="meta">{copy.draft} · </span>
            {task.custom}
          </p>
        )}
      </section>
      <div className="receipt-meta">
        <StatusMark status={task.status} resume={task.resume} />
      </div>
      <p>{copy[reasons[task.status]]}</p>
      <small className="meta">{copy.sessionNote}</small>
    </>
  );
}
