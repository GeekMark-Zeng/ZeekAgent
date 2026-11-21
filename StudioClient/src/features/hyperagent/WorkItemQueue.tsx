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

const labels: Record<string, string> = {
  ready: "Ready for dispatch",
  dispatched: "Dispatched to workspace",
  dispatch_blocked: "Workspace dispatch blocked",
  waiting_dependency: "Waiting for upstream delivery",
  awaiting_revalidation: "Waiting to verify updated inputs",
  awaiting_plan: "Awaiting a current plan",
  registered: "Work item registered",
  paused: "Paused",
  stopped: "Stopped",
  detached: "Detached from HyperAgent",
  review_required: "Recovery review required",
  workspace_unavailable: "Workspace unavailable",
  session_unavailable: "Session unavailable",
  queued: "Queued in workspace",
  running: "Running",
  waiting_input: "Waiting for input",
  waiting_approval: "Waiting for approval",
  verifying_checkpoint: "Waiting for checkpoint verification",
  resume_queued: "Waiting to resume",
  run_paused: "Execution paused",
  stopping: "Stopping",
  execution_finished: "Execution finished",
  execution_failed: "Execution failed",
};

const dispatchReasons: Record<string, string> = {
  source_receiver_mismatch: "The quoted request names a different workspace. Review its recipient.",
  required_source_route_denied:
    "The source does not authorize this model route.",
  source_dispatch_not_authorized:
    "These instructions were accepted for planning only. Start a new objective with dispatch enabled to run the task.",
  workspace_selection_changed:
    "The selected workspace changed. Confirm its identity in a new plan.",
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
            {record(edge.handoff).path ? (
              <code data-no-i18n title={text(record(edge.handoff).digest)}>
                {text(record(edge.handoff).path)} · v
                {number(record(edge.handoff).publication_version)}
              </code>
            ) : null}
          </div>
        ))}
        <Pager page={page} />
      </div>
    </Localized>
  );
}

export function TaskDetail({ row, goal }: { row: RecordValue; goal: string }) {
  const client = useClient();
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
  return (
    <Localized>
      <div className="hyper-task-detail">
        {!!info.row.management_state && <TaskControls key={id} task={info.row} />}
        <div>
          <span>Source revision</span>
          <b>{number(info.row.input_revision)}</b>
        </div>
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
        {info.row.dispatch_reason ? (
          <p title={text(info.row.dispatch_reason)}>
            {dispatchReasons[text(info.row.dispatch_reason)] ??
              text(info.row.dispatch_reason)}
          </p>
        ) : null}
        {info.row.session_id && info.row.workspace_id ? (
          <ReceivedInstructions task={info.row} />
        ) : null}
        {info.row.session_id && info.row.workspace_id ? (
          <WorkspaceExecution task={info.row} />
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
        {number(info.row.dependency_count ?? row.dependency_count) > 0 && (
          <><Dependencies
            key={String(info.row.input_revision)}
            id={id}
            goal={goal}
          /><JointHistory goal={goal} task={id} /></>
        )}
      </div>
    </Localized>
  );
}

function Items({ goal, state }: { goal: string; state: string }) {
  const page = useCoordinationPage("listHyperTasks", {
    objective_id: goal,
    ...(state && { activity: state }),
  });
  const [expanded, setExpanded] = useState("");
  const prefix = useId();
  const t = useTranslation();
  return (
    <div className="hyper-task-list">
      <PageMessage page={page} empty="No work items match this view." />
      {page.rows.map((row) => {
        const id = text(row.id),
          open = id === expanded,
          state = text(row.activity) || text(row.state);
        return (
          <section key={id}>
            <button
              type="button"
              className="hyper-task-row"
              aria-expanded={open}
              aria-controls={prefix + id}
              onClick={() => setExpanded(open ? "" : id)}
            >
              <Glyph name={open ? "caret" : "chevron"} size={13} />
              <span>
                <strong data-no-i18n>{text(row.outcome)}</strong>
                <small>
                  <span data-no-i18n>{text(row.workspace_name)}</span>
                  {" · "}
                  <span className={"hyper-queue-" + state}>
                    {t(labels[state] || state)}
                  </span>
                </small>
              </span>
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
}: {
  goal: string;
  revision: number;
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
      />
    </section>
  );
}
