import React from "react";
import { ArrowClockwise, ArrowUpRight } from "@phosphor-icons/react";
import { copy, workspace } from "./content.js";

export function workspaceNames(ids = []) {
  return ids.map((id) => workspace(id)[0]).join(", ");
}

export function CoordinationReply({ message, goal, onOpen, onRetry }) {
  if (message.kind === "clarification") {
    return (
      <div className="clarification">
        <p>
          {message.candidates.length === 1
            ? copy.singleCandidate
            : message.candidates.length
              ? copy.ambiguous
              : copy.whichWorkspace}
        </p>
        {message.candidates.length > 0 && (
          <ul className="candidate-list">
            {message.candidates.map((id) => {
              const details = copy.directory[id];
              return (
                <li key={id}>
                  <strong>{details.aliases[0]}</strong> <span>{workspace(id)[0]}</span>
                  <code>{details.path}</code>
                  <small>{details.recent}</small>
                </li>
              );
            })}
          </ul>
        )}
        <small className="meta">
          {goal.pendingInput?.id === message.inputId ? copy.noDispatch : copy.clarified}
        </small>
      </div>
    );
  }
  if (message.kind === "modelBlocked" || message.kind === "reminder") {
    return (
      <div className="clarification">
        <p>{copy[message.key]}</p>
        {goal.pendingInput?.reason === "model" && goal.pendingInput.noticeId === message.id && (
          <button className="inline" onClick={() => onRetry(message.inputId)}>
            <ArrowClockwise />
            {copy.retryInput}
          </button>
        )}
      </div>
    );
  }
  if (message.kind === "status") {
    return (
      <p>
        {workspaceNames(message.ids) || copy.statusSummary} ·{" "}
        {Object.entries(message.totals)
          .filter(([, amount]) => amount > 0)
          .map(([state, amount]) => `${copy[state]} ${amount}`)
          .join(" / ") || copy.emptyTasks}
      </p>
    );
  }
  if (message.kind === "sent" || message.kind === "executionSettings") {
    return (
      <>
        <p>{message.kind === "executionSettings" ? copy.workerUpdated : copy.routedNote}</p>
        <div className="routing-receipts">
          {message.ids.map((id) => (
            <button className="inline" key={id} onClick={() => onOpen(id)}>
              {workspace(id)[0]}
              <ArrowUpRight />
            </button>
          ))}
        </div>
      </>
    );
  }
  return null;
}
