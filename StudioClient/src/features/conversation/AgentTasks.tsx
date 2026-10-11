import { useRef, useState } from "react";
import { useClient } from "../../state/client-context";
import { number, record, text, type RecordValue } from "../../state/records";
import type { RequestOptions } from "../../bridge/channel-client";
import { ServiceError } from "../../bridge/protocol";
import { Badge, Button } from "../../ui";
import { Localized, useTranslation } from "../../i18n";
import "./agent-tasks.css";
import { AgentTaskMessages } from "./AgentTaskMessages";

function rejectedBeforeMutation(error: unknown) {
  return (
    error instanceof ServiceError &&
    [
      "version_conflict",
      "run_generation_conflict",
      "dependency_conflict",
      "invalid_request",
      "permission_denied",
    ].includes(error.code)
  );
}

export function taskName(task: RecordValue) {
  return text(record(task.contract).task, text(task.id));
}
export function taskStatus(task: RecordValue) {
  if (
    task.managed_by === "verification" &&
    ["succeeded", "accepted"].includes(text(task.status))
  )
    return "Check completed";
  const labels: Record<string, string> = {
    queued: "Queued",
    running: "Running",
    blocked: "Blocked",
    succeeded: "Awaiting acceptance",
    accepted: "Accepted",
    failed: "Failed",
    cancelling: "Stopping",
    cancelled: "Cancelled",
    unknown: "Recovery required",
  };
  return labels[text(task.status)] || text(task.status);
}
export function AgentTasks({
  tasks,
  run,
  onOpenOutput,
}: {
  tasks: RecordValue[];
  run: RecordValue;
  onOpenOutput?: (id: string) => void;
}) {
  if (!tasks.length) return null;
  return (
    <Localized>
      <section className="agent-tasks" aria-label="Agent tasks">
        <h4>
          Agent tasks{" "}
          <span className="count" data-no-i18n>
            {tasks.length}
          </span>
        </h4>
        {tasks.map((task) => (
          <TaskCard
            key={text(task.id)}
            task={task}
            tasks={tasks}
            run={run}
            onOpenOutput={onOpenOutput}
          />
        ))}
      </section>
    </Localized>
  );
}
function TaskCard({
  task,
  tasks,
  run,
  onOpenOutput,
}: {
  task: RecordValue;
  tasks: RecordValue[];
  run: RecordValue;
  onOpenOutput?: (id: string) => void;
}) {
  const t = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const contract = record(task.contract);
  const strings = (value: unknown) =>
    Array.isArray(value)
      ? value.filter((item): item is string => typeof item === "string")
      : [];
  const dependencies = strings(contract.depends_on);
  const paths = strings(contract.writable_paths);
  return (
    <Localized>
      <details
        className="agent-task"
        open={expanded}
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>
          <span className="agent-task-title">
            <span className="agent-task-name" data-no-i18n>
              {taskName(task)}
            </span>
            {task.managed_by === "verification" && (
              <span className="agent-task-kind">Automatic verification</span>
            )}
          </span>
          <Badge>{taskStatus(task)}</Badge>
        </summary>
        <div className="agent-task-content">
          <dl>
            <dt>Assigned Agent</dt>
            <dd data-no-i18n>{text(contract.agent)}</dd>
            <dt>Task identity</dt>
            <dd className="mono" data-no-i18n>
              {text(task.id)}
            </dd>
            {number(task.pending_message_count) > 0 && (
              <>
                <dt>Pending messages</dt>
                <dd data-no-i18n>{number(task.pending_message_count)}</dd>
              </>
            )}
            {dependencies.length > 0 && (
              <>
                <dt>Depends on</dt>
                <dd>
                  {dependencies.map((id) => (
                    <div key={id} data-no-i18n>
                      {taskName(tasks.find((item) => item.id === id) || { id })}
                    </div>
                  ))}
                </dd>
              </>
            )}
            <dt>Writable files</dt>
            <dd>
              {paths.length
                ? paths.map((path) => (
                    <div className="mono" key={path} data-no-i18n>
                      {path}
                    </div>
                  ))
                : t("Read-only")}
            </dd>
          </dl>
          {text(task.message) && (
            <p className="muted small" data-no-i18n>
              {text(task.message)}
            </p>
          )}
          {!!record(task.result).temporary_main && (
            <p className="muted small">
              Temporarily handled by the main Agent; the original assignment is
              retained.
            </p>
          )}
          {!!task.invocation_id && onOpenOutput && (
            <Button
              icon="chat"
              onClick={() => onOpenOutput(text(task.invocation_id))}
            >
              Open agent output
            </Button>
          )}
          <TaskMessages
            key={text(task.id)}
            task={task}
            run={run}
            expanded={expanded}
          />
        </div>
      </details>
    </Localized>
  );
}
function TaskMessages({
  task,
  run,
  expanded,
}: {
  task: RecordValue;
  run: RecordValue;
  expanded: boolean;
}) {
  const { api, connected } = useClient();
  const t = useTranslation();
  const id = text(task.id);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [error, setError] = useState("");
  const [outcome, setOutcome] = useState("");
  const pendingSend = useRef<{
    content: string;
    options: RequestOptions;
  } | null>(null);
  const pendingCancel = useRef<RequestOptions | null>(null);
  const active =
    [
      "queued",
      "running",
      "waiting_input",
      "waiting_approval",
      "paused",
    ].includes(text(run.status)) &&
    run.id === task.run_id &&
    !record(task.result).temporary_main;
  const mutable =
    active && ["queued", "running", "blocked"].includes(text(task.status));
  const options = (body: RecordValue): RequestOptions => ({
    path: { task_id: id },
    headers: {
      "If-Match": `"${number(task.revision)}"`,
      "Idempotency-Key": crypto.randomUUID(),
    },
    body: {
      expected_revision: number(task.revision),
      expected_generation: number(task.generation),
      ...body,
    },
  });
  const send = async () => {
    const content = draft.trim();
    if (!content || busy || !mutable || !connected) return;
    if (pendingSend.current?.content !== content)
      pendingSend.current = {
        content,
        options: options({
          client_message_id: crypto.randomUUID(),
          kind: "context",
          content,
        }),
      };
    setBusy(true);
    setError("");
    setOutcome("");
    try {
      const response = await api.mutate(
        "sendAgentTaskMessage",
        pendingSend.current.options,
      );
      setOutcome(
        record(response.data).delivered
          ? "Message delivered."
          : "Message queued; the Agent will receive it at a safe boundary.",
      );
      pendingSend.current = null;
      setDraft("");
    } catch (failure) {
      if (rejectedBeforeMutation(failure)) {
        pendingSend.current = null;
        api.refresh("listAgentTasks");
      }
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };
  const cancel = async () => {
    if (busy || !mutable || !connected) return;
    pendingCancel.current ||= options({});
    setBusy(true);
    setError("");
    setOutcome("");
    try {
      await api.mutate("cancelAgentTask", pendingCancel.current);
      pendingCancel.current = null;
      setConfirmCancel(false);
      setOutcome(
        "Cancellation requested; waiting for the Agent to stop safely.",
      );
    } catch (failure) {
      if (rejectedBeforeMutation(failure)) {
        pendingCancel.current = null;
        api.refresh("listAgentTasks");
      }
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Localized>
      <div className="agent-task-messages">
        <ol aria-label={t("Agent messages")}>
          <AgentTaskMessages taskId={id} enabled={!!id && expanded} />
        </ol>
        <label className="field">
          <span>Message to this Agent</span>
          <textarea
            rows={2}
            maxLength={32768}
            value={draft}
            disabled={!connected || !mutable || busy}
            onChange={(event) => setDraft(event.target.value)}
          />
        </label>
        <p className="muted small">
          Supplementary context does not expand the Agent's file permissions.
        </p>
        <div className="actions">
          <Button
            icon="send"
            disabled={!connected || !mutable || busy || !draft.trim()}
            onClick={() => void send()}
          >
            Send message
          </Button>
          {mutable && !confirmCancel && (
            <Button
              icon="stop"
              disabled={!connected || busy}
              onClick={() => setConfirmCancel(true)}
            >
              Cancel subtask
            </Button>
          )}
        </div>
        {confirmCancel && (
          <div
            className="agent-task-confirm"
            role="group"
            aria-label={t("Cancel this subtask?")}
          >
            <p>
              Stop this subtask at a safe boundary. Completed changes remain and
              still require review.
            </p>
            <div className="actions">
              <Button
                disabled={!connected || busy || !mutable}
                onClick={() => void cancel()}
              >
                Confirm cancellation
              </Button>
              <Button disabled={busy} onClick={() => setConfirmCancel(false)}>
                Keep running
              </Button>
            </div>
          </div>
        )}
        {outcome && (
          <p role="status" className="muted small">
            {t(outcome)}
          </p>
        )}
        {error && (
          <p role="alert" className="error-panel">
            {error}
          </p>
        )}
      </div>
    </Localized>
  );
}
