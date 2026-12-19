import React, { useEffect, useRef, useState } from "react";
import {
  ArrowRight,
  Check,
  CheckCircle,
  Copy,
  PaperPlaneTilt,
  ShieldCheck,
  StackSimple,
} from "@phosphor-icons/react";
import { copy, workspace } from "./content.js";
import { chatEntries } from "./coordination.mjs";
import { CoordinatorModel } from "./CoordinatorModel.jsx";
import { CoordinationReply } from "./CoordinationReply.jsx";
import { MessageHistory } from "./MessageHistory.jsx";
import { useComposerHeight } from "./use-composer-height.ts";

export function AgentAvatar({ large = false }) {
  return (
    <span className={`agent-avatar ${large ? "large" : ""}`} aria-hidden="true">
      <span className="control-tower" />
    </span>
  );
}

function UserMessage({ message }) {
  const [feedback, setFeedback] = useState("");
  const timer = useRef(null);
  const text = message.text ?? copy[message.key];
  useEffect(() => () => clearTimeout(timer.current), []);
  async function copyText() {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback(copy.messageCopied);
    } catch {
      setFeedback(copy.copyFailed);
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setFeedback(""), 2000);
  }
  return (
    <article className="user-message" data-user-turn={message.id}>
      <p>{text}</p>
      <footer className="message-footer">
        <time>{message.time}</time>
        <button type="button" onClick={copyText} aria-label={copy.copyMessage} title={copy.copyMessage}>
          {feedback === copy.messageCopied ? <Check size={14} /> : <Copy size={14} />}
        </button>
        <span role="status">{feedback}</span>
      </footer>
    </article>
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
      <div className="bot-content">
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
      <footer className="message-footer agent-receipt">
        <AgentAvatar />
        <span>{copy.agentName}</span>
        {message.modelRef && (
          <span className="model-stamp" title={copy.usedModel}>
            {copy.models.bindings[message.modelRef]?.name ?? message.modelRef}
          </span>
        )}
        <time>{message.time}</time>
      </footer>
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
  useComposerHeight(draft, inputRef);
  return (
    <>
      <MessageHistory messages={goal.messages}>
        {goal.messages.length > 0 ? (
          chatEntries(goal.messages).map((message) =>
            message.kind === "user" ? (
              <UserMessage key={message.id} message={message} />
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
          )
        ) : (
          <div className="blank-chat">
            <AgentAvatar large />
            <h2>{copy.emptyGoal}</h2>
            <p>{copy.emptyNote}</p>
          </div>
        )}
      </MessageHistory>
      <div className="composer-wrap">
        <form
          className="composer"
          onSubmit={(event) => {
            event.preventDefault();
            onSend();
          }}
        >
          <textarea
            rows={3}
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
            <div className="send-tray">
              <CoordinatorModel value={model} onChange={setModel} />
              <button
                type="submit"
                className="send"
                disabled={!draft.trim()}
                aria-label={copy.send}
                title={copy.send}
              >
                <PaperPlaneTilt size={16} />
              </button>
            </div>
          </div>
        </form>
        <div className="composer-help">
          <span>
            <kbd>Enter</kbd>
            {copy.sendHint}
          </span>
          <span>
            <kbd>Shift</kbd> + <kbd>Enter</kbd>
            {copy.newlineHint}
          </span>
        </div>
      </div>
    </>
  );
}
