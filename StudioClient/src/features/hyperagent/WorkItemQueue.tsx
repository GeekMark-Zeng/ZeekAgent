import { useEffect, useId, useState } from "react";
import { Localized, useTranslation } from "../../i18n";
import { useClient } from "../../state/client-context";
import { useQuery } from "../../state/queries";
import { number, record, text, type RecordValue } from "../../state/records";
import { Glyph } from "../../ui";
import { MenuSelect } from "../shared/MenuSelect";
import { PageMessage, Pager, useCoordinationPage } from "./CoordinationPage";
import { QueryError } from "./ObjectiveConversation";
import { WorkspaceExecution } from "./WorkspaceExecution";
import { JointHistory } from "./JointHistory";
import { TaskControls } from "./TaskControls";
import { ReceivedInstructions } from "./ReceivedInstructions";
import { HandoffFileLink } from "./HandoffFileLink";
import { QueueCounts } from "./QueueCounts";

import { activityAppearance, activityLabels as labels } from "./work-item-activity";
import { TaskReports } from "./WorkspaceReports";

const dispatchReasons: Record<string, string> = {
  model_reference_required: "Choose a configured provider and model for this work item.",
  reasoning_effort_unsupported: "Choose a reasoning level supported by this work item's model.",
  receiver_settings_unclear:
    "The original instruction leaves this work item's model or permissions unclear. Review its settings.",
  receiver_tool_calling_required: "File delivery requires tool calling on the workspace model and its fallbacks.",
  receiver_vision_required: "The workspace model and its fallbacks need image input for this task.",
  receiver_image_format_unsupported: "Choose a workspace model and fallbacks that accept the original image format.",
  receiver_image_unavailable: "The original task's image is unavailable. Review it in its workspace conversation.",
  adoption_source_changed: "The selected execution is no longer available. Review the original task.",
  adoption_source_finished: "The task finished before handover. Select a task to continue.",
  source_receiver_mismatch: "The quoted request names a different workspace. Review its recipient.",
  required_source_route_denied:
    "The source does not authorize this model route.",
  source_dispatch_not_authorized:
    "These instructions were accepted for planning only. Start a new objective with dispatch enabled to run the task.",
  workspace_selection_changed:
    "The selected workspace changed. Confirm its identity in a new plan.",
  session_destination_changed: "The selected session changed or is unavailable. Choose the session again.",
  source_revision_changed:
    "The original instruction no longer matches its recorded revision.",
  dispatch_preparation_failed:
    "The workspace could not be prepared for this task.",
  continuation_files_changed: "Workspace files changed after the checkpoint. Review the changes before continuing.",
  control_changed: "The work item changed while the checkpoint was being checked.",
  checkpoint_unavailable: "This execution has no confirmed checkpoint available for continuation.",
  run_limit_unverified: "The original permission record needs review.",
};

function Dependencies({ id, goal }: { id: string; goal: string }) {
  const page = useCoordinationPage(
    "listHyperTaskDependencies",
    { objective_id: goal },
    { task_id: id },
  );
  return (
    <Localized>
      <div className="hyper-prerequisites">
        <strong>Required deliveries</strong>
        <PageMessage page={page} empty="No prerequisites." />
        {page.rows.map((edge) => (
          <div key={text(edge.id)}>
            <span data-no-i18n>{text(edge.required_result)}</span>
            <small>
              <span data-no-i18n>{text(edge.upstream_outcome)}</span>
              {" · "}
              <span>
                {edge.state === "awaiting_workspace"
                  ? "Upstream workspace not chosen"
                  : edge.state === "available"
                    ? "File ready to read"
                    : edge.state === "read"
                      ? "File read by recipient"
                      : edge.state === "review_required"
                        ? "File access requires review"
                        : "Awaiting its delivery receipt"}
              </span>
            </small>
            {record(edge.handoff).id && (edge.state === "available" || edge.state === "read") ? (
              <HandoffFileLink key={text(record(edge.handoff).id)}
                task={id} goal={goal} handoff={record(edge.handoff)} />
            ) : null}
          </div>
        ))}
        <Pager page={page} />
      </div>
    </Localized>
  );
}

export function TaskDetail({ row, goal, focused = false }: { row: RecordValue; goal: string; focused?: boolean }) {
  const client = useClient();
  const t = useTranslation();
  const { api } = client;
  const id = text(row.id);
  const options = { path: { task_id: id }, query: { objective_id: goal } };
  const info = useQuery("getHyperTask", options);
  const key = api.key("getHyperTask", options);
  useEffect(() => () => api.evict("getHyperTask", options), [api, key]);
  if (info.error)
    return <QueryError message={info.error.message} retry={info.reload} />;
  if (!info.loaded)
    return (
      <Localized>
        <p className="hyper-muted">Loading…</p>
      </Localized>
    );
  const preferences = record(info.row.requested_settings);
  const settings = <>
        {!!info.row.management_state && <TaskControls key={id} task={info.row} />}
        <div>
          <span>Source revision</span>
          <b>{number(info.row.input_revision)}</b>
        </div>
        {record(info.row.execution).verification_strategy ? (
          <div>
            <span>Verification strategy</span>
            <b>{record(info.row.execution).verification_strategy === "goal" ? "Goal" : "Standard"}</b>
          </div>
        ) : null}
        {!info.row.settings_revision && preferences.model_ref ? (
          <div>
            <span>Requested model</span>
            <b data-no-i18n>{text(preferences.model_ref)}</b>
          </div>
        ) : null}
        {!info.row.settings_revision && preferences.permission_level ? (
          <div>
            <span>Requested permission</span>
            <b>{text(preferences.permission_level)}</b>
          </div>
        ) : null}
  </>;
  return (
    <Localized>
      <div className="hyper-task-detail">
        {focused && !!info.row.activity && <p className="hyper-focused-activity">
          <Glyph name={activityAppearance(text(info.row.activity)).icon} size={14} />
          {t(labels[text(info.row.activity)] || "Source unavailable")}</p>}
        {info.row.dispatch_reason ? (
          <p title={text(info.row.dispatch_reason)}>
            {dispatchReasons[text(info.row.dispatch_reason)] ??
              text(info.row.dispatch_reason)}
          </p>
        ) : null}
        {info.row.session_id && info.row.workspace_id ? (
          <button
            type="button"
            className="text-button"
            onClick={() => {
              client.selectWorkspace(text(info.row.workspace_id));
              client.selectSession(text(info.row.session_id));
            }}
          >
            Open workspace conversation
          </button>
        ) : null}
        {info.row.session_id && info.row.workspace_id
          ? <ReceivedInstructions task={info.row} initiallyOpen={focused} /> : null}
        {number(info.row.dependency_count ?? row.dependency_count) > 0 && (
          <><Dependencies
            key={String(info.row.input_revision) + ":" + number(info.row.dependency_revision)}
            id={id}
            goal={goal}
          /><JointHistory goal={goal} task={info.row} initiallyOpen={focused} /></>
        )}
        {info.row.session_id && info.row.workspace_id ? <>
          <WorkspaceExecution task={info.row} />
          <TaskReports task={info.row} />
        </> : null}
        {focused ? <details className="hyper-objective-technical">
          <summary>{t("Execution settings and controls")}</summary>
          {settings}</details> : settings}
      </div>
    </Localized>
  );
}

function Items({ goal, state, total, filter }: {
  goal: string; state: string; total: number; filter: (value: string) => void;
}) {
  const page = useCoordinationPage("listHyperTasks", {
    objective_id: goal,
    ...(state && { activity: state }),
  });
  const [expanded, setExpanded] = useState("");
  const prefix = useId();
  const t = useTranslation();
  const complete = !page.previous && !page.next && total === page.rows.length;
  return (
    <div className="hyper-task-list">
      <PageMessage page={page} empty="No work items match this view." />
      {!state && !page.error && page.loaded && (page.rows.length > 0 || total > 0) &&
        <QueueCounts rows={page.rows} complete={complete} goal={goal} filter={filter} />}
      {page.rows.map((row) => {
        const id = text(row.id),
          open = id === expanded,
          state = text(row.activity) || text(row.state);
        const appearance = activityAppearance(state);
        return (
          <section key={id}>
            <button
              type="button"
              className="hyper-task-row"
              data-tone={appearance.tone}
              aria-expanded={open}
              aria-controls={open ? prefix + id : undefined}
              onClick={() => setExpanded(open ? "" : id)}
            >
              <span className="hyper-task-symbol" aria-hidden="true">
                <Glyph
                  name={appearance.icon}
                  size={16}
                  className={appearance.busy ? "hyper-spinning" : undefined}
                />
              </span>
              <span className="hyper-task-copy">
                <span className="hyper-task-name">
                  <strong data-no-i18n>{text(row.outcome)}</strong>
                  {row.priority === "urgent" && ["ready", "waiting_capacity", "waiting_dependency", "waiting_session"]
                    .includes(state) && (
                    <span className="hyper-priority-mark" role="img" aria-label={t("Prioritized")} title={t("Prioritized")}>
                      <Glyph name="priority" weight="fill" size={13} />
                    </span>
                  )}
                </span>
                <small>
                  <span data-no-i18n>{text(row.workspace_name)}</span>
                  {" · "}
                  <span className="hyper-task-status">
                    {t(labels[state] || state)}
                  </span>
                </small>
              </span>
              <Glyph name={open ? "caret" : "chevron"} size={13} className="hyper-row-chevron" />
            </button>
            {open && (
              <div id={prefix + id}>
                <TaskDetail row={row} goal={goal} />
              </div>
            )}
          </section>
        );
      })}
      <Pager page={page} />
    </div>
  );
}

export function WorkItemQueue({
  goal,
  revision,
  total,
}: {
  goal: string;
  revision: number;
  total: number;
}) {
  const t = useTranslation();
  const [state, setState] = useState("");
  return (
    <section className="hyper-queue" aria-label={t("Workspace queue")}>
      <div className="hyper-queue-title">
        <strong>{t("Workspace queue")}</strong>
        <MenuSelect
          label="Filter work items"
          icon="checklist"
          value={state}
          options={[
            { value: "", label: t("All work items") },
            ...Object.entries(labels).map(([value, label]) => ({
              value,
              label: t(label),
            })),
          ]}
          panelWidth={215}
          onChange={setState}
        />
      </div>
      <Items
        key={JSON.stringify([goal, state, revision])}
        goal={goal}
        state={state}
        total={total}
        filter={setState}
      />
    </section>
  );
}
