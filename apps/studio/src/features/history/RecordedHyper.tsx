import { useState } from "react";
import { nameOf, record, records, text, type RecordValue } from "../../../../../packages/client-core/records";
import { useTranslation } from "../../../../../packages/design-system/i18n";
import { compactRequirement } from "../../../../../packages/client-core/hyperagent/requirement-text";
import { usePreferences } from "../../preferences";
import { Button, Glyph } from "../../../../../packages/design-system/ui";
import { useQuery } from "../../state/queries";
import { DeliveryCard, SynthesisCard } from "../hyperagent/DeliveryCards";
import { activityLabels } from "../hyperagent/work-item-activity";
import { workspaceReplyProse } from "../hyperagent/WorkspaceReplyContent";
import { briefWorkspaceReport } from "../hyperagent/WorkspaceSummary";
import { objectiveStatus } from "../hyperagent/objective-status";
import { RecordedList, useRecordedList } from "./RecordedList";
import { ArchivedBubble } from "./RecordedSession";
import "../hyperagent/delivery-cards.css";

type SessionJump = { openSession: (target: { id: string; workspace: string }) => void };

function TaskReports({ task, goal, openSession }: SessionJump & { task: RecordValue; goal: string }) {
  const t = useTranslation();
  const { preferences } = usePreferences();
  const filter = { path: { task_id: text(task.id) }, query: { objective_id: goal } };
  const detail = useQuery("getHyperTask", filter);
  const reports = useRecordedList("listHyperTaskReports", filter);
  const row = detail.row;
  const owner = row.id === task.id && row.objective_id === goal && row.workspace_id === task.workspace_id;
  return (
    <>
      {owner && text(row.session_id) && (
        <Button
          icon="chat"
          iconOnly={false}
          onClick={() => openSession({ id: text(row.session_id), workspace: text(row.workspace_id) })}
        >
          {t("Open workspace session")}
        </Button>
      )}
      {detail.error && <p role="alert">{detail.error.message}</p>}
      <RecordedList source={reports}>
        {(report) => (
          <div className="history-report" key={text(report.id)}>
            <time>
              {text(report.created_at) && new Date(text(report.created_at)).toLocaleString(preferences.language)}
            </time>
            <p data-no-i18n>{text(report.summary)}</p>
          </div>
        )}
      </RecordedList>
    </>
  );
}

function GoalDetails({ goal, openSession }: SessionJump & { goal: string }) {
  const t = useTranslation();
  const path = { objective_id: goal };
  const detail = useQuery("getHyperObjective", { path, query: { plan_view: "summary" } });
  const inputs = useRecordedList("listHyperObjectiveInputs", { path, query: { plan_view: "summary" } });
  const requirements = useRecordedList("listHyperRequirements", { path });
  const tasks = useRecordedList("listHyperTasks", { query: path });
  const [opened, open] = useState("");
  const row = detail.row;
  const decision = record(row.synthesis ?? record(row.completion).synthesis);
  return (
    <div className="history-goal">
      {detail.error && <p role="alert">{detail.error.message}</p>}
      <details className="history-instructions">
        <summary>{t("Original execution instructions")}</summary>
        <RecordedList source={inputs}>
          {(input) => (
            <p key={text(input.id)} data-no-i18n>
              {text(input.text)}
            </p>
          )}
        </RecordedList>
      </details>
      {row.review_required === true ? (
        <strong>{t("Recovery review required")}</strong>
      ) : (
        !!decision.status && <SynthesisCard decision={decision} />
      )}
      <h3>{t("Workspace tasks")}</h3>
      <RecordedList source={tasks}>
        {(task) => {
          const id = text(task.id);
          const active = opened === id;
          return (
            <div key={id} className="history-item">
              <button
                className="history-trigger"
                type="button"
                aria-expanded={active}
                onClick={() => open(active ? "" : id)}
              >
                <Glyph name="folder" size={15} />
                <strong data-no-i18n>{text(task.workspace_name)}</strong>
                <small>{t(activityLabels[text(task.activity)] || text(task.activity))}</small>
              </button>
              <p data-no-i18n>{text(task.outcome)}</p>
              {active && <TaskReports task={task} goal={goal} openSession={openSession} />}
            </div>
          );
        }}
      </RecordedList>
      <h3>{t("Delivery checklist")}</h3>
      <ul className="history-requirements">
        <RecordedList source={requirements}>
          {(item) => (
            <DeliveryCard
              key={text(item.id)}
              requirement={text(item.text)}
              state={text(item.state)}
              optional={item.required === false}
            />
          )}
        </RecordedList>
      </ul>
    </div>
  );
}

function notificationText(event: RecordValue, t: (key: string) => string) {
  if (event.state !== "recorded") return "";
  if (event.purpose === "execution_summary")
    return records(event.execution_summary)
      .map((item) => {
        const status =
          item.status === "completed"
            ? "Execution finished"
            : item.status === "failed"
              ? "Execution failed"
              : "Incomplete";
        return [
          text(item.workspace_name),
          t(status),
          item.verification_status === "incomplete" && t("Objective not yet accepted"),
        ]
          .filter(Boolean)
          .join(" · ");
      })
      .join("\n\n");
  const sources =
    event.purpose === "stage"
      ? records(event.stage_previews).filter((item) => item.kind === "message")
      : event.purpose === "workspace_report"
        ? [record(event.source)]
        : [];
  return sources
    .map((item) => {
      const excerpt = briefWorkspaceReport(workspaceReplyProse(item.label));
      return excerpt && [text(item.workspace_name), excerpt].filter(Boolean).join(" · ");
    })
    .filter(Boolean)
    .join("\n\n");
}

function HyperText({ owner }: { owner: { conversation_id: string } }) {
  const t = useTranslation();
  const turns = useRecordedList("listHyperConversationTurns", { path: owner });
  const inputs = useRecordedList("listHyperConversationInputs", { path: owner });
  const notices = useRecordedList("listHyperNotifications", {
    query: { ...owner, include_execution_summaries: true, include_stage_previews: true },
  });
  const linked = new Set(turns.rows.map((row) => text(row.input_id)).filter(Boolean));
  const messages: RecordValue[] = [];
  for (const row of turns.rows) {
    if (text(row.reply))
      messages.push({ id: "reply-" + row.id, at: row.responded_at || row.created_at, body: row.reply });
    if (text(row.text)) messages.push({ id: "turn-" + row.id, at: row.created_at, body: row.text, role: "user" });
  }
  for (const row of inputs.rows) {
    if (!linked.has(text(row.id)) && text(row.text))
      messages.push({ id: "input-" + row.id, at: row.created_at, body: row.text, role: "user" });
  }
  for (const event of notices.rows) {
    const body = notificationText(event, t);
    if (body) messages.push({ id: "event-" + event.id, at: event.published_at, body });
  }
  messages.sort((a, b) => (Date.parse(text(b.at)) || 0) - (Date.parse(text(a.at)) || 0));
  const pages = [turns, inputs, notices];
  const active = pages.find((part) => part.error) ?? pages.find((part) => part.next) ?? turns;
  return (
    <div className="history-scroll history-transcript">
      <RecordedList source={{ ...active, rows: messages, busy: pages.some((part) => part.busy) }}>
        {(entry) => (
          <ArchivedBubble
            key={text(entry.id)}
            role={text(entry.role)}
            content={text(entry.body)}
            at={text(entry.at)}
          />
        )}
      </RecordedList>
    </div>
  );
}

export function RecordedHyper({ conversation, openSession }: SessionJump & { conversation: RecordValue }) {
  const t = useTranslation();
  const owner = { conversation_id: text(conversation.id) };
  const goals = useRecordedList("listHyperObjectives", { query: owner });
  const [id, setId] = useState<string>();
  const selected = id ?? text(conversation.latest_objective_id);
  return (
    <>
      <header className="history-heading">
        <h2 data-no-i18n data-tooltip={nameOf(conversation)}>
          {compactRequirement(text(conversation.topic) || nameOf(conversation))}
        </h2>
      </header>
      <div className="history-hyper">
        <HyperText owner={owner} />
        <section className="history-scroll history-goals" aria-label={t("Objectives")}>
          <h3>{t("Objectives")}</h3>
          <RecordedList source={goals}>
            {(goal) => {
              const active = goal.id === selected;
              const status = objectiveStatus(goal, "history");
              return (
                <div key={text(goal.id)}>
                  <button
                    type="button"
                    className="history-trigger"
                    aria-expanded={active}
                    onClick={() => setId(active ? "" : text(goal.id))}
                  >
                    <Glyph name={status.icon} size={16} />
                    <strong data-no-i18n data-tooltip={nameOf(goal)}>
                      {compactRequirement(nameOf(goal))}
                    </strong>
                    <small>{t(status.label)}</small>
                  </button>
                  {active && <GoalDetails goal={text(goal.id)} openSession={openSession} />}
                </div>
              );
            }}
          </RecordedList>
        </section>
      </div>
    </>
  );
}
