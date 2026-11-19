import React, { useEffect, useRef } from "react";
import {
  ArrowElbowDownLeft,
  ArrowRight,
  ArrowUp,
  CaretDown,
  Check,
  CheckCircle,
  Crosshair,
  ShieldCheck,
  StackSimple,
  TreeStructure,
  UserCircle,
} from "@phosphor-icons/react";
import { copy, workspace } from "./content.js";
import { chatEntries, ORDER } from "./coordination.mjs";

export function AgentAvatar({ large = false }) {
  return (
    <span className={`agent-avatar ${large ? "large" : ""}`}>
      <TreeStructure size={large ? 31 : 19} weight="bold" />
    </span>
  );
}

function Plan({ onOpen }) {
  return (
    <div className="plan-card">
      <div className="plan-header">
        <StackSimple size={17} />
        <strong>{copy.planTitle}</strong>
        <span>{copy.planWidth}</span>
      </div>
      <div className="plan-steps">
        {[
          ["planFirst", "planFirstHint"],
          ["planSecond", "planSecondHint"],
        ].map(([title, hint], index) => (
          <div key={title}>
            <i className={index ? "second" : ""} />
            <span>
              <b>{copy[title]}</b>
              <small>{copy[hint]}</small>
            </span>
          </div>
        ))}
      </div>
      <button className="plan-link" onClick={() => onOpen(null)}>
        {copy.openDistribution}
        <ArrowRight size={14} />
      </button>
    </div>
  );
}

function BotMessage({ message, goal, onOpen, onReview }) {
  const { kind, taskId } = message;
  const task = taskId ? goal.tasks.find((item) => item.id === taskId) : null;
  return (
    <article className="bot-message">
      <AgentAvatar />
      <div className="bot-content">
        <div className="msg-by">
          <strong>{copy.agentName}</strong>
          <time>{message.time}</time>
        </div>
        {kind === "plan" && (
          <>
            <p>{copy.releasePlan}</p>
            <Plan onOpen={onOpen} />
          </>
        )}
        {kind === "attention" && (
          <>
            <p>{copy.attentionNote}</p>
            <button
              className="approval-link"
              onClick={() => (task.status === "approval" ? onReview(taskId) : onOpen(taskId))}
            >
              {task.status === "approval" ? <ShieldCheck size={16} /> : <Check size={16} />}
              {task.status === "approval" ? copy.reviewAction : copy.reviewed}
              <ArrowRight size={14} />
            </button>
          </>
        )}
        {kind === "milestone" && (
          <>
            <p>
              <strong className="mono">{message.finished.map((id) => workspace(id)[0]).join(", ")}</strong>{" "}
              {copy.finishedText}
              {message.started.length > 0 && (
                <>
                  {" "}
                  <strong className="mono">{message.started.map((id) => workspace(id)[0]).join(", ")}</strong>{" "}
                  {copy.startedText}
                </>
              )}
            </p>
            {message.complete && (
              <p className="success-text">
                <CheckCircle size={16} />
                {goal.id === "release" ? copy.finalNote : copy.finalSingle}
              </p>
            )}
          </>
        )}
        {kind === "dispatch" && (
          <p>
            <strong className="mono">{message.started.map((id) => workspace(id)[0]).join(", ")}</strong>{" "}
            {copy.startedText}
          </p>
        )}
        {kind === "decision" && <p>{copy[message.allow ? "allowedNote" : "deniedNote"]}</p>}
        {kind === "notice" && <p>{copy[message.key]}</p>}
        {kind === "sent" && (
          <p>
            {copy.sentPrefix}{" "}
            <button className="inline" onClick={() => onOpen(taskId)}>
              {workspace(taskId)[0]}
            </button>{" "}
            {copy.sentSuffix}
          </p>
        )}
      </div>
    </article>
  );
}

export function Conversation({
  goal,
  onOpen,
  onReview,
  onSend,
  draft,
  setDraft,
  target,
  setTarget,
  inputRef,
  error,
}) {
  const scrollRef = useRef(null);
  const lastCount = useRef(goal.messages.length);
  useEffect(() => {
    if (goal.messages.length > lastCount.current)
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
    lastCount.current = goal.messages.length;
  }, [goal.messages.length]);
  const recipientIds = goal.tasks.length
    ? goal.tasks.filter((task) => task.status !== "done").map((task) => task.id)
    : ORDER;
  return (
    <>
      <div className="chat-scroll" ref={scrollRef}>
        <div className="thread" role="log" aria-label={copy.channel} aria-live="polite">
          {goal.messages.length > 0 ? (
            <>
              <div className="date-rule">
                <span>{copy.today}</span>
              </div>
              {chatEntries(goal.messages).map((message) =>
                message.kind === "user" ? (
                  <article className="user-message" key={message.id}>
                    <div className="msg-by">
                      <time>{message.time}</time>
                      <strong>{copy.you}</strong>
                      <UserCircle size={16} />
                    </div>
                    <p>
                      {message.taskId && <span className="user-target">@{workspace(message.taskId)[0]} </span>}
                      {message.text ?? copy[message.key]}
                    </p>
                  </article>
                ) : (
                  <BotMessage key={message.id} message={message} goal={goal} onOpen={onOpen} onReview={onReview} />
                ),
              )}
            </>
          ) : (
            <div className="blank-chat">
              <AgentAvatar large />
              <h2>{copy.emptyGoal}</h2>
              <p>{copy.emptyNote}</p>
            </div>
          )}
        </div>
      </div>
      <div className="composer-wrap">
        <form
          className="composer"
          onSubmit={(event) => {
            event.preventDefault();
            onSend();
          }}
        >
          <textarea
            rows="2"
            ref={inputRef}
            aria-label={copy.send}
            value={draft}
            maxLength={1600}
            onChange={(event) => setDraft(event.target.value)}
            placeholder={goal.tasks.length ? copy.composerPlaceholder : copy.composerNew}
            onKeyDown={(event) => {
              if (
                event.key === "Enter" &&
                !event.shiftKey &&
                !event.nativeEvent.isComposing &&
                event.keyCode !== 229
              ) {
                event.preventDefault();
                onSend();
              }
            }}
          />
          <div className="composer-tools">
            <label className="target-select">
              <Crosshair size={16} />
              <span>{target ? workspace(target)[0] : goal.tasks.length ? copy.whole : copy.selectWorkspace}</span>
              <CaretDown size={10} />
              <select aria-label={copy.target} value={target} onChange={(event) => setTarget(event.target.value)}>
                <option value="">{goal.tasks.length ? copy.whole : copy.selectWorkspace}</option>
                {recipientIds.map((id) => (
                  <option key={id} value={id}>
                    {workspace(id)[0]}
                  </option>
                ))}
              </select>
            </label>
            <div className="send-tray">
              <span title={copy.shiftEnter}>
                {copy.enter}
                <ArrowElbowDownLeft size={12} />
              </span>
              <button
                type="submit"
                className="send"
                disabled={!draft.trim()}
                aria-label={copy.send}
                title={copy.send}
              >
                <ArrowUp size={19} weight="bold" />
              </button>
            </div>
          </div>
        </form>
        {error && (
          <small role="alert" className="composer-error">
            {error}
          </small>
        )}
      </div>
    </>
  );
}
