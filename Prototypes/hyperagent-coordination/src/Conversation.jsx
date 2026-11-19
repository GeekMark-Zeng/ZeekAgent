import React, { useEffect, useRef } from "react";
import {
  ArrowElbowDownLeft,
  ArrowRight,
  ArrowUp,
  Check,
  CheckCircle,
  Compass,
  ShieldCheck,
  StackSimple,
  UserCircle,
} from "@phosphor-icons/react";
import { copy, workspace } from "./content.js";
import { chatEntries } from "./coordination.mjs";
import { CoordinatorModel } from "./CoordinatorModel.jsx";
import { CoordinationReply } from "./CoordinationReply.jsx";

export function AgentAvatar({ large = false }) {
  return (
    <span className={`agent-avatar ${large ? "large" : ""}`}>
      <Compass size={large ? 33 : 21} weight="bold" />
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

function BotMessage({ message, goal, onOpen, onReview, onRetry }) {
  const { kind, taskId } = message;
  const task = taskId ? goal.tasks.find((item) => item.id === taskId) : null;
  return (
    <article className="bot-message">
      <AgentAvatar />
      <div className="bot-content">
        <div className="msg-by">
          <strong>{copy.agentName}</strong>
          <time>{message.time}</time>
          {message.modelRef && (
            <small className="model-stamp" title={copy.usedModel}>
              {copy.models.bindings[message.modelRef]?.name ?? message.modelRef}
            </small>
          )}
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
                {copy.finalSingle}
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
        <CoordinationReply message={message} goal={goal} onOpen={onOpen} onRetry={onRetry} />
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
  model,
  setModel,
  onRetry,
  inputRef,
}) {
  const scrollRef = useRef(null);
  const lastCount = useRef(goal.messages.length);
  useEffect(() => {
    if (goal.messages.length > lastCount.current)
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
    lastCount.current = goal.messages.length;
  }, [goal.messages.length]);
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
                    <p>{message.text ?? copy[message.key]}</p>
                  </article>
                ) : (
                  <BotMessage
                    key={message.id}
                    message={message}
                    goal={goal}
                    onOpen={onOpen}
                    onReview={onReview}
                    onRetry={onRetry}
                  />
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
            placeholder={
              goal.pendingInput?.reason === "target"
                ? copy.clarifyPlaceholder
                : goal.tasks.length
                  ? copy.composerPlaceholder
                  : copy.composerNew
            }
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
            <CoordinatorModel value={model} onChange={setModel} />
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
      </div>
    </>
  );
}
